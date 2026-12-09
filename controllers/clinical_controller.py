"""Validação, processamento assíncrono e submissão de registos clínicos."""

from __future__ import annotations

import io
import tkinter as tk
import tkinter.filedialog
import tkinter.font
from pathlib import Path
from tkinter import messagebox
from typing import TYPE_CHECKING

# import pyrealsense2 as rs
from PIL import Image

from core.submission import PendingMaskSubmission
from security.auth_service import (
    AuthenticationError,
    AuthorizationError,
    Permission,
)
from services.audit_outbox import deliver_submission_events
from services.audit_service import AuditIntegrityError
from services.clinical_submission import commit_clinical_revision
from services.clinical_validation import (
    ROI_JSON_KEYS,
    ValidationError,
    validate_clinical_data,
    validate_roi_points,
)
from services.image_service import (
    ImageIdentityConflictError,
)
from services.json_repository import (
    JsonRepository,
    JsonRepositoryError,
    RecordConflictError,
)
from services.mask_service import (
    combine_masks,
    resize_mask,
    validate_mask_bytes,
)
from services.mask_worker import (
    MaskGenerationCancelled,
    MaskGenerationResult,
    MaskGenerationSnapshot,
)

if TYPE_CHECKING:
    from ComentarioEspecialista import MainWindow


def enter_data(self: MainWindow) -> bool:
    if self._pending_mask_submission is not None:
        messagebox.showwarning(
            "Gravação em curso",
            "Aguarde pela conclusão da geração da máscara.",
            parent=self.window,
        )
        return False
    if not self._require_permission(Permission.SUBMIT_RECORDS):
        return False
    if self.invalid_saved_locations:
        messagebox.showerror(
            "Localização não validada",
            "O formato da localização anatómica existente não é válido; "
            "o registo não foi alterado.",
            parent=self.window,
        )
        return False
    localizacao = [key for key, (counting, *_bounds) in self.num_click.items() if counting % 2 == 1]
    localizacao.extend(self.unrecognized_locations)
    try:
        clinical_data = validate_clinical_data(
            {**self._read_clinical_fields(), "localizacao": localizacao},
            tuple(self.num_click) + tuple(self.unrecognized_locations),
        )
        roi_data = {
            json_key: validate_roi_points(getattr(self, roi_attribute), category)
            for category, json_key, roi_attribute in (
                ("background", ROI_JSON_KEYS["background"], "roi_background"),
                ("wound", ROI_JSON_KEYS["wound"], "roi_ferida"),
                ("necrotic", ROI_JSON_KEYS["necrotic"], "roi_necrotico"),
                ("infected", ROI_JSON_KEYS["infected"], "roi_infetado"),
                ("healthy", ROI_JSON_KEYS["healthy"], "roi_sao"),
            )
        }
        if self._active_photo_paths is not None and self._active_mask_path is not None:
            self._start_mask_submission(clinical_data, roi_data)
            return False
        self.guardar_em_json(clinical_data, roi_data)
    except ValidationError as error:
        messagebox.showwarning("Dados inválidos", str(error), parent=self.window)
        return False
    except (RecordConflictError, ImageIdentityConflictError, AuthenticationError, OSError) as error:
        _report_submission_error(self, error)
        return False

    self._reset_form_after_submission()
    return True


def _start_mask_submission(
    self: MainWindow,
    clinical_data: dict[str, object],
    roi_data: dict[str, list],
) -> None:
    photo = self._active_photo_paths
    record_path = self._active_record_path
    if photo is None or record_path is None:
        raise ImageIdentityConflictError(
            "A identidade da fotografia ou do registo já não está disponível."
        )
    annotations = {
        category: tuple(roi_data[json_key]) for category, json_key in ROI_JSON_KEYS.items()
    }
    snapshot = MaskGenerationSnapshot.from_annotations(
        self._record_version,
        annotations,
    )
    try:
        job_id = self._mask_worker.submit(snapshot)
    except RuntimeError as error:
        messagebox.showwarning(
            "Geração de máscara indisponível",
            str(error),
            parent=self.window,
        )
        return

    clinical_snapshot = dict(clinical_data)
    locations = clinical_snapshot.get("localizacao")
    if isinstance(locations, list):
        clinical_snapshot["localizacao"] = list(locations)
    roi_snapshot = {key: list(points) for key, points in roi_data.items()}
    self._pending_mask_submission = PendingMaskSubmission(
        job_id,
        clinical_snapshot,
        roi_snapshot,
        self._form_snapshot(),
        photo.image_id,
        record_path,
        self._record_version,
    )
    self.submeter_button.configure(
        text="Cancelar geração",
        command=self._cancel_mask_submission,
        state=tk.NORMAL,
    )
    self._schedule_mask_result_poll()


def _cancel_mask_submission(self: MainWindow) -> None:
    pending = self._pending_mask_submission
    if pending is None or not self._mask_worker.cancel(pending.job_id):
        return
    self.submeter_button.configure(text="A cancelar…", state=tk.DISABLED)


def _schedule_mask_result_poll(self: MainWindow) -> None:
    if self._mask_poll_scheduled:
        return
    self._mask_poll_scheduled = True
    self.window.after(30, self._poll_mask_generation_results)


def _poll_mask_generation_results(self: MainWindow) -> None:
    self._mask_poll_scheduled = False
    for result in self._mask_worker.poll():
        self._finish_mask_submission(result)
    if self._pending_mask_submission is not None:
        self._schedule_mask_result_poll()


def _finish_mask_submission(self: MainWindow, result: MaskGenerationResult) -> None:
    pending = self._pending_mask_submission
    if pending is None or pending.job_id != result.job_id:
        return
    self._pending_mask_submission = None
    self.submeter_button.configure(
        text="Submeter Informação",
        command=self.enter_data,
        state=tk.NORMAL,
    )
    if isinstance(result.error, MaskGenerationCancelled):
        messagebox.showinfo(
            "Geração cancelada",
            "A máscara foi cancelada e o registo não foi guardado.",
            parent=self.window,
        )
        return
    if result.error is not None or result.content is None:
        messagebox.showerror(
            "Falha ao gerar máscara",
            "A máscara não pôde ser validada. O registo não foi guardado.",
            parent=self.window,
        )
        return
    active_photo = self._active_photo_paths
    if (
        active_photo is None
        or active_photo.image_id != pending.photo_id
        or self._active_record_path != pending.record_path
        or self._record_version != pending.revision
        or result.revision != pending.revision
        or self._form_snapshot() != pending.form_snapshot
    ):
        messagebox.showwarning(
            "Dados alterados",
            "Os dados ou a fotografia mudaram durante a geração da máscara. "
            "Nada foi guardado; reveja e submeta novamente.",
            parent=self.window,
        )
        return
    try:
        self.guardar_em_json(
            pending.clinical_data,
            pending.roi_data,
            mask_content=result.content,
        )
    except (RecordConflictError, ImageIdentityConflictError, AuthenticationError, OSError) as error:
        _report_submission_error(self, error)
    else:
        self._reset_form_after_submission()


def _report_submission_error(self: MainWindow, error: Exception) -> None:
    if isinstance(error, RecordConflictError):
        messagebox.showwarning("Registo alterado noutra instância", str(error), parent=self.window)
    elif isinstance(error, ImageIdentityConflictError):
        messagebox.showerror("Identidade da fotografia alterada", str(error), parent=self.window)
    elif isinstance(error, (AuthenticationError, AuthorizationError)):
        messagebox.showwarning("Acesso indisponível", str(error), parent=self.window)
    else:
        messagebox.showerror(
            "Falha ao guardar",
            "Os dados não foram confirmados como guardados. Verifique as "
            "permissões e tente novamente.",
            parent=self.window,
        )


def guardar_em_json(
    self: MainWindow,
    clinical_data: dict[str, object],
    roi_data: dict[str, list],
    *,
    mask_content: bytes | None = None,
) -> None:
    if not self._require_permission(Permission.EDIT_ANNOTATIONS):
        raise AuthorizationError("O perfil não está autorizado a editar este registo.")
    self.application_state.begin_transaction()
    try:
        self._guardar_em_json(clinical_data, roi_data, mask_content=mask_content)
    except Exception as error:
        self.application_state.finish_transaction(success=False)
        self.application_state.set_error(type(error).__name__)
        try:
            record_path = self._active_record_path
            self._record_audit_event(
                "clinical_record_submission",
                result="failure",
                record_id=record_path.name if record_path is not None else "application",
                previous_revision_id=self._record_version,
                new_revision_id=None,
            )
        except (OSError, ValueError) as audit_error:
            messagebox.showwarning(
                "Falha de gravação e auditoria",
                "A gravação não foi confirmada e a falha também não pôde ser "
                f"registada na auditoria: {audit_error}",
                parent=self.window,
            )
        raise
    self.application_state.finish_transaction(
        success=True,
        revision=self._record_version,
    )


def _guardar_em_json(
    self: MainWindow,
    clinical_data: dict[str, object],
    roi_data: dict[str, list],
    *,
    mask_content: bytes | None = None,
) -> None:
    self.auth_service.require(self.auth_session, Permission.EDIT_ANNOTATIONS)
    if self._active_record_path is not None:
        record_path = self._active_record_path
    else:
        record_path = Path(self.make_path(self.filename))

    self._record_audit_event(
        "clinical_record_submission",
        result="started",
        record_id=record_path.name,
        previous_revision_id=self._record_version,
    )
    record_existed = record_path.is_file()
    previous_revision_id = self._record_version
    existing_data = self.json_repository.load(record_path) if record_path.is_file() else {}
    comment_changed = clinical_data["comentario"] != existing_data.get("comentario", "")
    operations = _submission_operations(
        record_existed, existing_data, clinical_data, roi_data, comment_changed
    )
    updates = {**clinical_data, **roi_data}
    if isinstance(existing_data.get("idade"), str):
        updates["idade"] = str(clinical_data["idade"])
    audit = None
    mask_path = self._active_mask_path if self._active_photo_paths is not None else None
    if mask_path is not None:
        if mask_content is None:
            mask = combine_masks(
                {
                    "background": self.images_for_mixed_roi["background"],
                    "wound": self.images_for_mixed_roi["ferida"],
                    "necrotic": self.images_for_mixed_roi["necrotico"],
                    "infected": self.images_for_mixed_roi["infetado"],
                    "healthy": self.images_for_mixed_roi["sao"],
                }
            )
            buffer = io.BytesIO()
            Image.fromarray(resize_mask(mask, (640, 480))).save(
                buffer,
                format="PNG",
            )
            mask_content = buffer.getvalue()
        else:
            validate_mask_bytes(mask_content)
    if record_path.suffix.lower() == ".json":
        audit = self.audit_service
        if audit is None:
            raise AuditIntegrityError("O serviço de auditoria não está inicializado.")
        self._record_version, warning = commit_clinical_revision(
            auth=self.auth_service,
            session=self.auth_session,
            audit=audit,
            record=record_path,
            mask=mask_path,
            record_content=self.json_repository.serialize_updates(record_path, updates),
            mask_content=mask_content if mask_path is not None else None,
            previous_revision=previous_revision_id,
            operations=operations,
            photo=self._active_photo_paths if mask_path is not None else None,
            registry=getattr(self, "_gallery_registry", None),
        )
        if warning:
            messagebox.showwarning("Dados guardados", warning, parent=self.window)
    elif self._record_version is not None:
        self.json_repository.save_if_unchanged(
            record_path,
            updates,
            self._record_version,
        )
        self._record_version = self.json_repository.fingerprint(record_path)
    else:
        self.json_repository.save(record_path, updates)
        self._record_version = self.json_repository.fingerprint(record_path)
    if comment_changed:
        try:
            with open(
                self.make_path("ja_comentado", ".txt"),
                "a",
                encoding="utf-8",
            ) as file:
                file.write(f"{record_path.name}\n")
        except OSError:
            messagebox.showwarning(
                "Registo guardado",
                "Os dados foram guardados, mas não foi possível atualizar a lista de comentários.",
                parent=self.window,
            )
    try:
        if audit is not None:
            deliver_submission_events(record_path, audit)
        else:
            for operation in operations:
                self._record_audit_event(
                    operation,
                    result="success",
                    record_id=record_path.name,
                    previous_revision_id=previous_revision_id,
                    new_revision_id=self._record_version,
                )
    except (OSError, ValueError) as error:
        self.application_state.audit_pending = True
        messagebox.showerror(
            "Dados guardados; auditoria pendente",
            "A revisão foi guardada. A auditoria necessita de intervenção. "
            f"Não repita a gravação: {error}",
            parent=self.window,
        )


def _submission_operations(
    record_existed: bool,
    existing_data: dict,
    clinical_data: dict[str, object],
    roi_data: dict[str, list],
    comment_changed: bool,
) -> list[str]:
    operations = []
    if not record_existed:
        operations.append("clinical_record_created")
    if any(
        existing_data.get(field) != value
        for field, value in clinical_data.items()
        if field != "comentario"
    ):
        operations.append("clinical_fields_modified")
    if comment_changed:
        operations.append("specialist_comment_modified")
    for field, points in roi_data.items():
        previous_points = existing_data.get(field, [])
        if previous_points == points:
            continue
        if not previous_points and points:
            action = "created"
        elif not points:
            action = "deleted"
        else:
            action = "modified"
        operations.append(f"annotation_{action}:{field}")
    operations.append("clinical_record_submitted")
    return operations


def load_record_with_recovery(self: MainWindow, path: str | Path) -> dict | None:
    try:
        return self.json_repository.load(path)
    except JsonRepositoryError as error:
        backup_exists = Path(f"{path}.bak").is_file()
        if backup_exists and messagebox.askyesno(
            "Recuperar registo",
            "O registo não pode ser lido. Pretende restaurar a cópia "
            "de segurança? O ficheiro danificado será preservado.",
            parent=self.window,
        ):
            if not self._require_permission(Permission.RESTORE_BACKUPS):
                return None
            record_id = Path(path).name
            try:
                previous_revision = JsonRepository.fingerprint(path)
                self._record_audit_event(
                    "backup_restoration",
                    result="started",
                    record_id=record_id,
                    previous_revision_id=previous_revision,
                )
            except (OSError, ValueError) as audit_error:
                messagebox.showerror(
                    "Auditoria indisponível",
                    "A cópia não foi restaurada porque não foi possível "
                    f"iniciar o registo da operação: {audit_error}",
                    parent=self.window,
                )
                return None
            try:
                recovered_data = self.json_repository.restore_from_backup(path)
            except (JsonRepositoryError, OSError, ValueError) as recovery_error:
                audit_failure = ""
                try:
                    self._record_audit_event(
                        "backup_restoration",
                        result="failure",
                        record_id=record_id,
                        previous_revision_id=previous_revision,
                    )
                except (OSError, ValueError) as audit_error:
                    audit_failure = (
                        f" A falha também não pôde ser registada na auditoria: {audit_error}"
                    )
                messagebox.showerror(
                    "Falha na recuperação",
                    f"{recovery_error}{audit_failure}",
                    parent=self.window,
                )
                return None
            new_revision = JsonRepository.fingerprint(path)
            try:
                self._record_audit_event(
                    "backup_restoration",
                    result="success",
                    record_id=record_id,
                    previous_revision_id=previous_revision,
                    new_revision_id=new_revision,
                )
            except (OSError, ValueError) as audit_error:
                messagebox.showerror(
                    "Registo recuperado; auditoria indisponível",
                    "A cópia foi restaurada, mas o resultado não pôde ser "
                    f"registado: {audit_error}",
                    parent=self.window,
                )
                return recovered_data
            messagebox.showinfo(
                "Registo recuperado",
                "O registo foi restaurado a partir da cópia de segurança.",
                parent=self.window,
            )
            return recovered_data
        messagebox.showerror(
            "Registo indisponível",
            str(error),
            parent=self.window,
        )
        return None


def _form_snapshot(self: MainWindow) -> tuple:
    """Captura os campos editáveis e as anotações atuais sem expor conteúdo."""
    roi_attributes = (
        "roi_background",
        "roi_ferida",
        "roi_necrotico",
        "roi_infetado",
        "roi_sao",
    )
    fields = tuple(self._read_clinical_fields().values())
    roi = tuple(tuple(getattr(self, attribute, ())) for attribute in roi_attributes)
    anatomy = tuple((name, values[0] % 2) for name, values in self.num_click.items()) + tuple(
        self.unrecognized_locations
    )
    return fields, roi, anatomy


def _has_unsaved_changes(self: MainWindow) -> bool:
    if self._saved_form_snapshot is None:
        return False
    is_dirty = self._form_snapshot() != self._saved_form_snapshot
    self.application_state.unsaved_changes = is_dirty
    return is_dirty


def _ask_unsaved_action(self: MainWindow) -> str:
    if not self._has_unsaved_changes():
        return "discard"
    answer = messagebox.askyesnocancel(
        "Alterações por guardar",
        "Existem alterações por guardar. Pretende guardá-las antes de sair?",
        parent=self.window,
    )
    if answer is True:
        return "save"
    if answer is False:
        return "discard"
    return "cancel"
