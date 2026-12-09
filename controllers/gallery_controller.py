"""Coordenação da seleção e reassociação de fotografias."""

from __future__ import annotations

import tkinter as tk
import tkinter.filedialog
import tkinter.font
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

# import pyrealsense2 as rs
from security.auth_service import (
    Permission,
)
from services.audit_service import AuditIntegrityError
from services.image_service import (
    ImageAssociationError,
    ImageIdentityConflictError,
    ImageRecordRegistry,
    PhotoPaths,
)

if TYPE_CHECKING:
    from ComentarioEspecialista import MainWindow


def _select_gallery_photo(self: MainWindow, photo_name: str) -> None:
    self._gallery_generation += 1
    self._discard_gallery_thumbnail_results()
    self.chosen_photo_name = photo_name
    self.roi_scene()


def _resolve_gallery_photo_conflict(self: MainWindow, photo_name: str) -> None:
    registry = getattr(self, "_gallery_registry", None)
    if registry is None:
        messagebox.showerror(
            "Associação indisponível",
            "Não foi possível carregar as associações desta fotografia.",
            parent=self.window,
        )
        return
    try:
        details = registry.conflict_details(photo_name)
    except ImageAssociationError:
        details = None
    if details is None:
        messagebox.showerror(
            "Conflito não resolúvel",
            "Não existe uma associação histórica inequívoca para esta fotografia. "
            "Os dados existentes foram preservados.",
            parent=self.window,
        )
        return

    dialog = tk.Toplevel(self.window)
    dialog.title("Resolver associação da fotografia")
    dialog.transient(self.window)
    dialog.resizable(False, False)
    dialog.grab_set()
    content = ttk.Frame(dialog, padding=18)
    content.grid(row=0, column=0, sticky="nsew")
    ttk.Label(
        content,
        text="A identidade desta fotografia não corresponde ao registo guardado.",
        wraplength=520,
        font=("Segoe UI", 12, "bold"),
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))

    reason = getattr(registry, "conflicts", {}).get(photo_name)
    ttk.Label(
        content,
        text=f"Motivo: {reason or 'conflito de identidade'}",
        wraplength=520,
    ).grid(row=1, column=0, columnspan=2, sticky="w", pady=4)
    ttk.Label(content, text=f"Fotografia atual: {photo_name}").grid(
        row=2, column=0, columnspan=2, sticky="w", pady=4
    )
    ttk.Label(content, text=f"Registo anterior: {details['record_name']}").grid(
        row=3, column=0, columnspan=2, sticky="w", pady=4
    )
    ttk.Label(content, text=f"ID da fotografia associada: {details['image_id']}").grid(
        row=4, column=0, columnspan=2, sticky="w", pady=4
    )
    ttk.Label(
        content,
        text=(
            f"JSON: {'disponível' if details['record_exists'] else 'indisponível'} · "
            f"Máscara: {'disponível' if details['mask_exists'] else 'indisponível'}"
        ),
    ).grid(row=5, column=0, columnspan=2, sticky="w", pady=4)
    ttk.Label(
        content,
        text=(
            "Escolha uma ação apenas após confirmar que a fotografia corresponde "
            "ao registo clínico. Cancelar mantém a edição bloqueada."
        ),
        wraplength=520,
    ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 14))

    def apply_association(action: str) -> None:
        if not self._require_permission(Permission.REASSOCIATE_IMAGES):
            return
        if action == "existing_record":
            prompt = (
                "Associar esta fotografia ao registo existente? As anotações e a "
                "máscara desse registo serão carregadas para a imagem atual."
            )
        else:
            prompt = (
                "Criar um registo independente? O JSON e a máscara históricos "
                "permanecerão intactos, mas deixarão de estar associados automaticamente."
            )
        if not messagebox.askyesno(
            "Confirmar reassociação",
            prompt,
            parent=dialog,
        ):
            return
        try:
            _, audit_warning = self._reassociate_with_audit(
                registry,
                photo_name,
                action=action,
                record_id=str(details["record_name"]),
            )
        except (
            ImageAssociationError,
            ImageIdentityConflictError,
            OSError,
            ValueError,
        ) as error:
            messagebox.showerror(
                "Reassociação não concluída",
                str(error),
                parent=dialog,
            )
            return
        dialog.grab_release()
        dialog.destroy()
        if audit_warning:
            messagebox.showerror(
                "Associação aplicada; auditoria indisponível",
                audit_warning,
                parent=self.window,
            )
            self.regen_comentar()
            return
        messagebox.showinfo(
            "Associação atualizada",
            "A fotografia foi associada conforme a opção confirmada. "
            "Os dados existentes não foram removidos.",
            parent=self.window,
        )
        self.regen_comentar()

    ttk.Button(
        content,
        text="Associar ao registo existente",
        command=lambda: apply_association("existing_record"),
    ).grid(row=7, column=0, sticky="ew", padx=(0, 6), pady=(0, 6))
    ttk.Button(
        content,
        text="Criar registo independente",
        command=lambda: apply_association("new_record"),
    ).grid(row=7, column=1, sticky="ew", padx=(6, 0), pady=(0, 6))
    ttk.Button(
        content,
        text="Cancelar",
        command=dialog.destroy,
    ).grid(row=9, column=0, columnspan=2, sticky="e")
    if registry.has_previous_association(photo_name):
        ttk.Button(
            content,
            text="Restaurar associação anterior",
            command=lambda: self._restore_gallery_photo_association(
                photo_name,
                dialog=dialog,
            ),
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 8))
    dialog.wait_visibility()
    dialog.focus_set()


def _reassociate_with_audit(
    self: MainWindow,
    registry: ImageRecordRegistry,
    photo_name: str,
    *,
    action: str,
    record_id: str,
) -> tuple[PhotoPaths, str | None]:
    operation = f"image_reassociation_{action}"
    self._record_audit_event(
        operation,
        result="started",
        record_id=record_id,
    )
    try:
        result = registry.reassociate_photo(
            photo_name,
            action=action,
            confirmed=True,
            auth_service=self.auth_service,
            session=self.auth_session,
        )
    except (ImageAssociationError, ImageIdentityConflictError, OSError, ValueError):
        try:
            self._record_audit_event(
                operation,
                result="failure",
                record_id=record_id,
            )
        except (OSError, ValueError) as audit_error:
            raise AuditIntegrityError(
                "A reassociação falhou e não foi possível registar o resultado."
            ) from audit_error
        raise
    try:
        self._record_audit_event(
            operation,
            result="success",
            record_id=record_id,
        )
    except (OSError, ValueError):
        return result, (
            "A reassociação foi aplicada, mas não foi possível registar "
            "o resultado no trilho de auditoria."
        )
    return result, None


def _restore_gallery_photo_association(
    self: MainWindow,
    photo_name: str,
    *,
    dialog: tk.Toplevel | None = None,
) -> None:
    if not self._require_permission(Permission.REASSOCIATE_IMAGES):
        return
    registry = getattr(self, "_gallery_registry", None)
    if registry is None:
        messagebox.showerror(
            "Associação indisponível",
            "Não foi possível carregar as associações desta fotografia.",
            parent=self.window,
        )
        return
    if not messagebox.askyesno(
        "Restaurar associação anterior",
        "Restaurar o mapeamento anterior? O registo e a máscara não serão "
        "alterados. A fotografia atual poderá voltar a ficar bloqueada "
        "se não corresponder à identidade anterior.",
        parent=dialog or self.window,
    ):
        return
    record_id = "application"
    try:
        details = registry.conflict_details(photo_name)
        if details is not None:
            record_id = str(details["record_name"])
        self._record_audit_event(
            "image_association_restoration",
            result="started",
            record_id=record_id,
        )
        registry.restore_previous_association(
            photo_name,
            confirmed=True,
            auth_service=self.auth_service,
            session=self.auth_session,
        )
    except (ImageAssociationError, ImageIdentityConflictError, OSError, ValueError) as error:
        error_message = str(error)
        try:
            self._record_audit_event(
                "image_association_restoration",
                result="failure",
                record_id=record_id,
            )
        except (OSError, ValueError):
            error_message += " O resultado também não pôde ser registado na auditoria."
        messagebox.showerror(
            "Restauro não concluído",
            error_message,
            parent=dialog or self.window,
        )
        return
    audit_warning: str | None
    try:
        self._record_audit_event(
            "image_association_restoration",
            result="success",
            record_id=record_id,
        )
    except (OSError, ValueError):
        audit_warning = (
            "A associação foi restaurada, mas não foi possível registar "
            "o resultado no trilho de auditoria."
        )
    else:
        audit_warning = None
    if dialog is not None:
        dialog.grab_release()
        dialog.destroy()
    if audit_warning:
        messagebox.showerror(
            "Associação restaurada; auditoria indisponível",
            audit_warning,
            parent=self.window,
        )
        self.regen_comentar()
        return
    messagebox.showinfo(
        "Associação restaurada",
        "O mapeamento anterior foi restaurado. Os ficheiros clínicos permanecem inalterados.",
        parent=self.window,
    )
    self.regen_comentar()
