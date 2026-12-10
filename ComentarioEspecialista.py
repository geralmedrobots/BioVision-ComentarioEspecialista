"""Ponto de entrada e composição da janela principal do BioVision."""

import os
import queue
import tkinter as tk
import tkinter.filedialog
import tkinter.font
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox
from typing import Any

# import pyrealsense2 as rs
import numpy as np
from PIL import Image
from PIL import ImageTk as ImageTk

from controllers import (
    annotation_controller,
    clinical_controller,
    gallery_controller,
    session_controller,
)
from controllers.drive_startup import ligar_no_arranque
from controllers.roi_editor import ROIEditorMixin
from core.application_state import ROI_STAGES, ApplicationState
from core.submission import PendingMaskSubmission as PendingMaskSubmission
from core.version import __version__ as __version__
from security.auth_service import (
    AuthenticatedSession,
    AuthenticationError,
    AuthorizationError,
    AuthService,
    Permission,
)
from services.audit_outbox import deliver_submission_events
from services.audit_service import AuditIntegrityError, AuditResult, AuditService
from services.coordinate_service import ImageTransform
from services.image_service import (
    ImageRecordRegistry,
    PhotoPaths,
)
from services.json_repository import (
    JsonRepository,
)
from services.mask_worker import (
    MaskGenerationWorker,
)
from services.transaction_service import (
    AUDIT_OUTBOX_SUFFIX,
    recover_transaction,
)
from views import clinical_view, gallery_view
from views.anatomical_layout import ANATOMICAL_REGIONS
from views.login_view import LoginDialog, default_account_path
from views.theme import configure_theme
from views.window_widgets import WindowWidgets

ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


class MainWindow(ROIEditorMixin, WindowWidgets):
    """Composição da sessão e dos componentes da interface."""

    _anatomical_scale = 1.0

    _gallery_ambiguous_photos: set[str]
    _gallery_batch_size: int
    _gallery_column_count: int
    _gallery_commented_records: set[str]
    _gallery_drag_start_view: float
    _gallery_drag_start_y: int
    _gallery_dragged: bool
    _gallery_generation: int
    _gallery_photo_names: list[str]
    _gallery_photo_paths: dict[str, PhotoPaths]
    _gallery_registry: ImageRecordRegistry
    _session_check_id: str | None
    create_container: int
    filename: str
    n: str

    _on_gallery_mousewheel = gallery_view._on_gallery_mousewheel
    _on_gallery_pointer_press = gallery_view._on_gallery_pointer_press
    _on_gallery_pointer_motion = gallery_view._on_gallery_pointer_motion
    _on_gallery_pointer_release = gallery_view._on_gallery_pointer_release
    _layout_gallery_cards = gallery_view._layout_gallery_cards
    _resize_gallery_content = gallery_view._resize_gallery_content
    _on_gallery_scroll = gallery_view._on_gallery_scroll
    _load_gallery_batch = gallery_view._load_gallery_batch
    _schedule_gallery_thumbnail_poll = gallery_view._schedule_gallery_thumbnail_poll
    _publish_gallery_thumbnail = gallery_view._publish_gallery_thumbnail
    _discard_gallery_thumbnail_results = gallery_view._discard_gallery_thumbnail_results
    _drain_gallery_thumbnail_results = gallery_view._drain_gallery_thumbnail_results
    _create_gallery_card = gallery_view._create_gallery_card
    _bind_gallery_navigation = gallery_view._bind_gallery_navigation
    regen_comentar = gallery_view.regen_comentar
    alterar_imagens_local_anatomico = clinical_view.alterar_imagens_local_anatomico
    load_image = clinical_view.load_image
    _require_image_asset_path = staticmethod(clinical_view._require_image_asset_path)
    save_selection = clinical_view.save_selection
    pop_up_keyboard = clinical_view.pop_up_keyboard
    redraw_canvas = clinical_view.redraw_canvas
    setup_form_scene = clinical_view.setup_form_scene
    regen_form_scene = clinical_view.regen_form_scene
    _apply_read_only_form = clinical_view._apply_read_only_form
    _reset_form_after_submission = clinical_view._reset_form_after_submission
    forget_grid_slaves = clinical_view.forget_grid_slaves
    reopen = clinical_view.reopen
    _select_gallery_photo = gallery_controller._select_gallery_photo
    _resolve_gallery_photo_conflict = gallery_controller._resolve_gallery_photo_conflict
    _reassociate_with_audit = gallery_controller._reassociate_with_audit
    _restore_gallery_photo_association = gallery_controller._restore_gallery_photo_association
    cancelar = annotation_controller.cancelar
    voltar_atras = annotation_controller.voltar_atras
    mostrar_ferida = annotation_controller.mostrar_ferida
    mostrar_necrotico = annotation_controller.mostrar_necrotico
    mostrar_infetado = annotation_controller.mostrar_infetado
    mostrar_sao = annotation_controller.mostrar_sao
    create_mask = annotation_controller.create_mask
    roi_scene = annotation_controller.roi_scene
    clean = annotation_controller.clean
    enter_data = clinical_controller.enter_data
    _start_mask_submission = clinical_controller._start_mask_submission
    _cancel_mask_submission = clinical_controller._cancel_mask_submission
    _schedule_mask_result_poll = clinical_controller._schedule_mask_result_poll
    _poll_mask_generation_results = clinical_controller._poll_mask_generation_results
    _finish_mask_submission = clinical_controller._finish_mask_submission
    guardar_em_json = clinical_controller.guardar_em_json
    _guardar_em_json = clinical_controller._guardar_em_json
    load_record_with_recovery = clinical_controller.load_record_with_recovery
    _form_snapshot = clinical_controller._form_snapshot
    _read_clinical_fields = clinical_view.read_clinical_fields
    _clear_clinical_form = clinical_view.clear_clinical_form
    _has_unsaved_changes = clinical_controller._has_unsaved_changes
    _ask_unsaved_action = clinical_controller._ask_unsaved_action
    _schedule_session_check = session_controller._schedule_session_check
    _check_session_expiry = session_controller._check_session_expiry
    _open_backup_manager = session_controller._open_backup_manager
    _on_backup_restored = session_controller._on_backup_restored
    _open_user_manager = session_controller._open_user_manager
    request_close = session_controller.request_close
    _shutdown_thumbnail_executor = session_controller._shutdown_thumbnail_executor

    path = "BioVision"

    images_anatomical_local: list[str | bool] = [
        os.path.join(ASSET_DIR, "fp.jpg"),
        True,
        os.path.join(ASSET_DIR, "pp_new.png"),
        True,
        os.path.join(ASSET_DIR, "face anterior.jpg"),
        False,
        os.path.join(ASSET_DIR, "pé.jpg"),
        False,
    ]

    @property
    def roi_background(self) -> list[int | float]:
        return self.application_state.roi_points["background"]

    @roi_background.setter
    def roi_background(self, points: list[int | float]) -> None:
        self.application_state.roi_points["background"] = points

    @property
    def roi_ferida(self) -> list[int | float]:
        return self.application_state.roi_points["ferida"]

    @roi_ferida.setter
    def roi_ferida(self, points: list[int | float]) -> None:
        self.application_state.roi_points["ferida"] = points

    @property
    def roi_infetado(self) -> list[int | float]:
        return self.application_state.roi_points["infetado"]

    @roi_infetado.setter
    def roi_infetado(self, points: list[int | float]) -> None:
        self.application_state.roi_points["infetado"] = points

    @property
    def roi_necrotico(self) -> list[int | float]:
        return self.application_state.roi_points["necrotico"]

    @roi_necrotico.setter
    def roi_necrotico(self, points: list[int | float]) -> None:
        self.application_state.roi_points["necrotico"] = points

    @property
    def roi_sao(self) -> list[int | float]:
        return self.application_state.roi_points["sao"]

    @roi_sao.setter
    def roi_sao(self, points: list[int | float]) -> None:
        self.application_state.roi_points["sao"] = points

    @property
    def _active_record_path(self) -> Path | None:
        return self.application_state.active_record_path

    @_active_record_path.setter
    def _active_record_path(self, path: Path | None) -> None:
        self.application_state.set_record_path(path)

    @property
    def _active_mask_path(self) -> Path | None:
        return self.application_state.active_mask_path

    @_active_mask_path.setter
    def _active_mask_path(self, path: Path | None) -> None:
        self.application_state.set_mask_path(path)

    @property
    def _record_version(self) -> str | None:
        return self.application_state.record_revision

    @_record_version.setter
    def _record_version(self, revision: str | None) -> None:
        self.application_state.set_revision(revision)

    @property
    def _active_photo_paths(self) -> PhotoPaths | None:
        return self.application_state.photo_paths

    @_active_photo_paths.setter
    def _active_photo_paths(self, photo: PhotoPaths | None) -> None:
        if photo is None:
            self.application_state.photo_paths = None
            return
        self.application_state.select_photo(photo, self._record_version)

    @property
    def chosen_photo_name(self) -> str:
        return self.application_state.selected_photo_name

    @chosen_photo_name.setter
    def chosen_photo_name(self, name: str) -> None:
        self.application_state.set_selected_photo_name(name)

    @property
    def current_stage(self) -> str:
        return self.application_state.active_roi_category

    @current_stage.setter
    def current_stage(self, category: str) -> None:
        self.application_state.set_roi_category(category)

    def _require_permission(self, permission: Permission) -> bool:
        try:
            self.auth_service.require(self.auth_session, permission)
        except (AuthenticationError, AuthorizationError) as error:
            if getattr(self, "audit_service", None) is not None:
                try:
                    self._record_audit_event(
                        f"authorization_denied:{permission.value}",
                        result="failure",
                    )
                except (OSError, ValueError) as audit_error:
                    messagebox.showerror(
                        "Auditoria indisponível",
                        str(audit_error),
                        parent=self.window,
                    )
                    return False
            messagebox.showwarning(
                "Acesso indisponível",
                str(error),
                parent=self.window,
            )
            return False
        return True

    def __init__(
        self,
        window,
        auth_service: AuthService,
        auth_session: AuthenticatedSession,
        *,
        ligar_drive: bool = False,
    ):
        # Setup window
        self.window = window
        self.window.title("BioVision — Comentário Especialista")
        self.auth_service = auth_service
        self.auth_session = auth_session
        self.audit_service: AuditService | None = None
        self.application_state = ApplicationState()
        self.images_anatomical_local = list(type(self).images_anatomical_local)
        self.num_click: dict[str, list[Any]] = {
            name: [0, *values] for name, values in ANATOMICAL_REGIONS.items()
        }
        self.images_for_mixed_roi = {
            name: np.zeros((720, 1280, 3), dtype=np.uint8) for name in ROI_STAGES
        }
        self.unrecognized_locations: list[str] = []
        self.invalid_saved_locations = False
        self.json_repository = JsonRepository()
        self._saved_form_snapshot: tuple | None = None
        self.image_transform: ImageTransform | None = None
        self.original_image: Image.Image | None = None
        self._roi_undo: dict[str, list[list[int | float]]] = {}
        self._roi_redo: dict[str, list[list[int | float]]] = {}
        self._roi_stroke_snapshot: list[int | float] | None = None
        self._roi_edit_mode = False
        self._roi_insert_pending = False
        self._selected_roi_vertex: int | None = None
        self._roi_edit_error: str | None = None
        self._pan_start: tuple[int, int, float, float] | None = None
        self._thumbnail_executor: ThreadPoolExecutor | None = None
        self._thumbnail_results: queue.Queue[tuple[int, str, Image.Image | None]] = queue.Queue()
        self._thumbnail_jobs: dict[str, Future[Image.Image]] = {}
        self._mask_worker = MaskGenerationWorker()
        self._pending_mask_submission: PendingMaskSubmission | None = None
        self._mask_poll_scheduled = False
        self._gallery_thumbnail_buttons: dict[str, tk.Button] = {}
        self._gallery_thumbnail_statuses: dict[str, str] = {}
        self._gallery_thumbnail_pending = 0
        self._gallery_thumbnail_poll_scheduled = False
        self._gallery_generation = 0
        self._session_check_id = None
        self._gallery_next_index: int = 0
        self._gallery_load_pending: bool = False
        # self.window.geometry("1000x490")
        self.window.attributes("-fullscreen", True)
        self.window.protocol("WM_DELETE_WINDOW", self.request_close)
        self.window.bind("<Escape>", self.request_close)

        if not self._require_permission(Permission.VIEW_RECORDS):
            self.auth_service.logout(self.auth_session)
            self.window.destroy()
            return

        # Setup ./BioVision/ path
        if not self.setup_path():
            self.auth_service.logout(self.auth_session)
            self.window.destroy()
            return
        self.audit_service = AuditService(Path(self.path) / ".biovision-audit.jsonl")
        try:
            self.audit_service.verify()
        except OSError as error:
            messagebox.showerror(
                "Auditoria indisponível",
                "O trilho de auditoria não passou a verificação de integridade. "
                f"Não é seguro abrir esta pasta: {error}",
                parent=self.window,
            )
            self.auth_service.logout(self.auth_session)
            self.window.destroy()
            return
        if not self._recover_pending_transactions():
            self.auth_service.logout(self.auth_session)
            self.window.destroy()
            return
        try:
            for pending in Path(self.path).glob(f"*.json{AUDIT_OUTBOX_SUFFIX}"):
                record = pending.with_name(pending.name.removesuffix(AUDIT_OUTBOX_SUFFIX))
                deliver_submission_events(record, self.audit_service)
            self._record_audit_event("session_started", result="success")
        except (OSError, ValueError) as error:
            messagebox.showerror(
                "Auditoria indisponível",
                f"Não é seguro iniciar o trabalho clínico sem registar a sessão: {error}",
                parent=self.window,
            )
            self.auth_service.logout(self.auth_session)
            self.window.destroy()
            return

        self.setup_form_scene()

        # Start on camera scene
        self.regen_comentar()
        self._schedule_session_check()
        if ligar_drive:
            ligar_no_arranque(self.window, auth_session.username, Path(__file__).resolve().parent)

    def _record_audit_event(
        self,
        operation: str,
        *,
        result: AuditResult,
        record_id: str | None = None,
        previous_revision_id: str | None = None,
        new_revision_id: str | None = None,
    ) -> None:
        if self.audit_service is None:
            raise AuditIntegrityError("O serviço de auditoria não está inicializado.")
        active_path = self._active_record_path
        self.audit_service.record_event(
            specialist_id=self.auth_session.username,
            record_id=record_id or (active_path.name if active_path else "application"),
            operation=operation,
            previous_revision_id=previous_revision_id,
            new_revision_id=new_revision_id,
            result=result,
        )

    # ---- Utility Functions ----#
    def make_path(self, filename: str, ext: str = "") -> str:
        return os.path.normpath(os.path.join(self.path, filename + ext))

    def _recover_pending_transactions(self) -> bool:
        """Recupera transações pendentes antes de mostrar registos clínicos."""
        record_id = "application"
        try:
            journals = Path(self.path).glob("*.json.biovision-txn.json")
            for journal in journals:
                record_id = journal.name.removesuffix(".biovision-txn.json")
                recover_transaction(journal)
                try:
                    self._record_audit_event(
                        "transaction_recovery",
                        result="success",
                        record_id=record_id,
                    )
                except (OSError, ValueError) as audit_error:
                    messagebox.showerror(
                        "Recuperação concluída; auditoria indisponível",
                        "A transação foi recuperada, mas não foi possível registar "
                        f"o resultado. O conjunto permanece bloqueado: {audit_error}",
                        parent=self.window,
                    )
                    return False
        except (OSError, ValueError) as recovery_error:
            audit_failure = ""
            try:
                self._record_audit_event(
                    "transaction_recovery",
                    result="failure",
                    record_id=record_id,
                )
            except (OSError, ValueError):
                audit_failure = " A falha também não pôde ser registada na auditoria."
            messagebox.showerror(
                "Recuperação necessária",
                "Não foi possível concluir uma gravação interrompida. "
                "Os dados permanecem protegidos; solicite apoio técnico antes "
                f"de editar este conjunto de fotografias: {recovery_error}.{audit_failure}",
                parent=self.window,
            )
            return False
        return True

    def _validate_json_file(self, path: Path) -> None:
        self.json_repository.load(path)

        # self.roi_canvas.bind("<Button-1>", self.start_draw)
        # self.roi_canvas.bind(
        #     "<B1-Motion>", lambda event: self.draw(event, self.roi_ferida)
        # )

    def setup_path(self) -> bool:
        self.path = tk.filedialog.askdirectory(
            parent=self.window, title="Selecionar pasta BioVision"
        )
        if not self.path:
            return False
        try:
            with open(
                self.make_path("ja_comentado", ".txt"),
                "x",
                encoding="utf-8",
            ) as file:
                file.write("")
        except FileExistsError:
            pass
        except OSError:
            messagebox.showerror(
                "Pasta indisponível",
                "Não foi possível criar o ficheiro de estado na pasta selecionada.",
                parent=self.window,
            )
            return False
        return True


def main() -> None:
    root = tk.Tk()
    root.withdraw()
    configure_theme(root)
    try:
        timeout = int(os.environ.get("BIOVISION_SESSION_TIMEOUT_SECONDS", "900"))
        auth_service = AuthService(
            default_account_path(),
            session_timeout_seconds=timeout,
        )
        auth_session = LoginDialog(root, auth_service).show()
    except (AuthenticationError, OSError, ValueError) as error:
        messagebox.showerror(
            "Autenticação indisponível",
            str(error),
            parent=root,
        )
        root.destroy()
        return
    if auth_session is None:
        root.destroy()
        return
    root.deiconify()
    MainWindow(root, auth_service, auth_session, ligar_drive=True)
    root.mainloop()


if __name__ == "__main__":
    main()
