"""Gestão gráfica das cópias de segurança de uma revisão clínica."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox, ttk

from security.auth_service import (
    AuthenticatedSession,
    AuthenticationError,
    AuthorizationError,
    AuthService,
    Permission,
)
from services.audit_service import AuditResult, AuditService
from services.backup_service import (
    BackupError,
    RevisionBackup,
    create_revision_backup,
    list_valid_backups,
    restore_revision_backup,
)
from services.json_repository import JsonRepository
from services.transaction_service import FileTransactionCommittedError


class BackupManagerDialog:
    """Dialog para verificar, criar e restaurar revisões JSON/máscara."""

    def __init__(
        self,
        parent: tk.Tk | tk.Toplevel,
        record_path: Path,
        mask_path: Path,
        auth_service: AuthService,
        session: AuthenticatedSession,
        audit_service: AuditService,
        on_restored: Callable[[], None],
    ) -> None:
        self.record_path = record_path
        self.mask_path = mask_path
        self.auth_service = auth_service
        self.session = session
        self.audit_service = audit_service
        self.on_restored = on_restored
        self.backups: list[RevisionBackup] = []
        self.window = tk.Toplevel(parent)
        self.window.title("Cópias de segurança")
        self.window.transient(parent)
        self.window.geometry("760x400")
        self.window.minsize(560, 300)
        self.window.grid_columnconfigure(0, weight=1)
        self.window.grid_rowconfigure(1, weight=1)

        ttk.Label(
            self.window,
            text=f"Revisões verificadas de {record_path.name}",
            font=("Segoe UI", 12, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=10)

        self.table = ttk.Treeview(
            self.window,
            columns=("created", "revision"),
            show="headings",
            selectmode="browse",
        )
        self.table.heading("created", text="Data de criação (UTC)")
        self.table.heading("revision", text="Identificador da revisão")
        self.table.column("created", width=210, stretch=False)
        self.table.column("revision", width=450, stretch=True)
        self.table.grid(row=1, column=0, sticky="nsew", padx=12)

        scrollbar = ttk.Scrollbar(self.window, orient="vertical", command=self.table.yview)
        scrollbar.grid(row=1, column=1, sticky="ns", pady=0)
        self.table.configure(yscrollcommand=scrollbar.set)

        actions = ttk.Frame(self.window)
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=12)
        actions.grid_columnconfigure(0, weight=1)
        ttk.Button(actions, text="Atualizar", command=self.refresh).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Button(actions, text="Criar cópia", command=self.create_backup).grid(
            row=0, column=1, padx=6
        )
        ttk.Button(actions, text="Restaurar selecionada", command=self.restore_selected).grid(
            row=0, column=2, padx=6
        )
        ttk.Button(actions, text="Fechar", command=self.window.destroy).grid(
            row=0, column=3, sticky="e"
        )
        self.refresh()

    def refresh(self) -> None:
        self.table.delete(*self.table.get_children())
        try:
            self.backups = list_valid_backups(self.record_path)
        except BackupError as error:
            self.backups = []
            messagebox.showerror(
                "Cópias indisponíveis",
                str(error),
                parent=self.window,
            )
            return
        for backup in self.backups:
            self.table.insert(
                "",
                "end",
                iid=backup.revision_id,
                values=(
                    backup.created_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
                    backup.revision_id,
                ),
            )

    def create_backup(self) -> None:
        try:
            self.auth_service.require(self.session, Permission.CREATE_BACKUPS)
        except (AuthenticationError, AuthorizationError) as error:
            error_message = str(error)
            try:
                self._audit_event(
                    "authorization_denied:create_backup",
                    previous_revision_id=None,
                    new_revision_id=None,
                    result="failure",
                )
            except (OSError, ValueError) as audit_error:
                error_message = f"{error} A auditoria também falhou: {audit_error}"
            messagebox.showerror(
                "Operação não autorizada",
                error_message,
                parent=self.window,
            )
            return
        try:
            self._audit_event(
                "backup_created",
                previous_revision_id=None,
                new_revision_id=None,
                result="started",
            )
            backup = create_revision_backup(
                self.record_path,
                self.mask_path,
                authorization=(self.auth_service, self.session),
            )
        except (BackupError, OSError, ValueError) as error:
            messagebox.showerror(
                "Falha ao criar cópia",
                str(error),
                parent=self.window,
            )
            return
        try:
            self._audit_event(
                "backup_created",
                previous_revision_id=None,
                new_revision_id=backup.revision_id,
                result="success",
            )
        except (OSError, ValueError) as error:
            self.refresh()
            messagebox.showerror(
                "Cópia criada; auditoria indisponível",
                f"A cópia {backup.revision_id} foi criada, mas o evento não "
                f"pôde ser registado: {error}",
                parent=self.window,
            )
            return
        self.refresh()
        messagebox.showinfo(
            "Cópia criada",
            f"A revisão {backup.revision_id} foi verificada e guardada.",
            parent=self.window,
        )

    def _audit_event(
        self,
        operation: str,
        *,
        previous_revision_id: str | None,
        new_revision_id: str | None,
        result: AuditResult,
    ) -> None:
        self.audit_service.record_event(
            specialist_id=self.session.username,
            record_id=self.record_path.name,
            operation=operation,
            previous_revision_id=previous_revision_id,
            new_revision_id=new_revision_id,
            result=result,
        )

    def restore_selected(self) -> None:
        selected = self.table.selection()
        if not selected:
            messagebox.showwarning(
                "Seleção necessária",
                "Selecione uma revisão antes de restaurar.",
                parent=self.window,
            )
            return
        revision_id = selected[0]
        backup = next(
            (item for item in self.backups if item.revision_id == revision_id),
            None,
        )
        if backup is None:
            messagebox.showerror(
                "Revisão indisponível",
                "Atualize a lista e selecione uma revisão íntegra.",
                parent=self.window,
            )
            return
        confirmed = messagebox.askyesno(
            "Confirmar restauro",
            "O registo JSON e a máscara atuais serão substituídos em conjunto. "
            "A operação cria primeiro uma cópia da revisão atual, quando válida. "
            "Pretende continuar?",
            parent=self.window,
        )
        if not confirmed:
            return
        try:
            self.auth_service.require(self.session, Permission.CREATE_BACKUPS)
            self.auth_service.require(self.session, Permission.RESTORE_BACKUPS)
        except (AuthenticationError, AuthorizationError) as error:
            error_message = str(error)
            try:
                self._audit_event(
                    "authorization_denied:restore_backup",
                    previous_revision_id=None,
                    new_revision_id=revision_id,
                    result="failure",
                )
            except (OSError, ValueError) as audit_error:
                error_message = f"{error} A auditoria também falhou: {audit_error}"
            messagebox.showerror(
                "Restauro não autorizado",
                error_message,
                parent=self.window,
            )
            return
        previous_revision: str | None = None
        try:
            previous_revision = JsonRepository.fingerprint(self.record_path)
            self._audit_event(
                "backup_restoration",
                previous_revision_id=previous_revision,
                new_revision_id=backup.revision_id,
                result="started",
            )
            if self.record_path.is_file() and self.mask_path.is_file():
                current_backup = create_revision_backup(
                    self.record_path,
                    self.mask_path,
                    authorization=(self.auth_service, self.session),
                )
                self._audit_event(
                    "backup_created_before_restore",
                    previous_revision_id=previous_revision,
                    new_revision_id=current_backup.revision_id,
                    result="success",
                )
            restore_revision_backup(
                backup.directory,
                self.record_path,
                self.mask_path,
                auth_service=self.auth_service,
                session=self.session,
                audit=self.audit_service,
            )
        except FileTransactionCommittedError as warning:
            messagebox.showwarning(
                "Restauro confirmado",
                str(warning),
                parent=self.window,
            )
            self.window.destroy()
            self.on_restored()
            return
        except (BackupError, OSError, ValueError, PermissionError) as error:
            try:
                self._audit_event(
                    "backup_restoration",
                    previous_revision_id=previous_revision,
                    new_revision_id=backup.revision_id,
                    result="failure",
                )
            except (OSError, ValueError) as audit_error:
                error = BackupError(f"{error} A auditoria também falhou: {audit_error}")
            messagebox.showerror(
                "Falha ao restaurar",
                str(error),
                parent=self.window,
            )
            self.refresh()
            return
        messagebox.showinfo(
            "Restauro concluído",
            "A revisão e a máscara correspondentes foram restauradas.",
            parent=self.window,
        )
        self.window.destroy()
        self.on_restored()
