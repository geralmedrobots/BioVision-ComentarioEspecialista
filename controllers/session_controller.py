"""Ciclo de vida da sessão e acesso à gestão de contas e cópias."""

from __future__ import annotations

import time
from tkinter import messagebox
from typing import TYPE_CHECKING

# import pyrealsense2 as rs
from security.auth_service import (
    AuthenticationError,
    AuthorizationError,
    Permission,
)
from services.audit_service import AuditIntegrityError
from views.account_view import AccountManagerDialog
from views.backup_view import BackupManagerDialog
from views.login_view import LoginDialog

if TYPE_CHECKING:
    from ComentarioEspecialista import MainWindow


def _schedule_session_check(self: MainWindow) -> None:
    if self.window.winfo_exists():
        self._session_check_id = self.window.after(10_000, self._check_session_expiry)


def _check_session_expiry(self: MainWindow) -> None:
    if self._session_check_id is not None:
        self.window.after_cancel(self._session_check_id)
        self._session_check_id = None
    try:
        self.auth_service.require(self.auth_session, Permission.VIEW_RECORDS)
    except AuthorizationError:
        remaining = 0.0
    except AuthenticationError as error:
        messagebox.showerror(
            "Sessão bloqueada",
            str(error),
            parent=self.window,
        )
        self._shutdown_thumbnail_executor()
        self.auth_service.logout(self.auth_session)
        self.window.destroy()
        return
    else:
        remaining = self.auth_session.expires_at - time.monotonic()
    if remaining > 0:
        delay = min(10_000, max(1_000, int(remaining * 1000)))
        self._session_check_id = self.window.after(delay, self._check_session_expiry)
        return

    self.window.withdraw()
    try:
        replacement = LoginDialog(self.window, self.auth_service).show()
    except (AuthenticationError, OSError) as error:
        messagebox.showerror(
            "Sessão bloqueada",
            str(error),
            parent=self.window,
        )
        self._shutdown_thumbnail_executor()
        self.auth_service.logout(self.auth_session)
        self.window.destroy()
        return
    if replacement is None:
        self._session_check_id = self.window.after(30_000, self._check_session_expiry)
        return
    if replacement.username.casefold() != self.auth_session.username.casefold():
        self.auth_service.logout(replacement)
        messagebox.showwarning(
            "Especialista diferente",
            "Para preservar o contexto clínico aberto, inicie sessão com a mesma "
            "conta ou cancele e tente novamente.",
            parent=self.window,
        )
        self._session_check_id = self.window.after(30_000, self._check_session_expiry)
        return
    self.auth_session = replacement
    try:
        self._record_audit_event("session_reauthenticated", result="success")
    except (OSError, ValueError) as error:
        messagebox.showerror(
            "Auditoria indisponível",
            f"A sessão não pode ser retomada sem registo de auditoria: {error}",
            parent=self.window,
        )
        self.auth_service.logout(replacement)
        self._shutdown_thumbnail_executor()
        self.window.destroy()
        return
    self.window.deiconify()
    self._schedule_session_check()


def _open_backup_manager(self: MainWindow) -> None:
    if not self._require_permission(Permission.VIEW_RECORDS):
        return
    record_path = self._active_record_path
    mask_path = self._active_mask_path
    if record_path is None or mask_path is None:
        messagebox.showwarning(
            "Registo indisponível",
            "Selecione uma fotografia com registo e máscara antes de gerir cópias.",
            parent=self.window,
        )
        return
    if self.audit_service is None:
        messagebox.showerror(
            "Auditoria indisponível",
            "Não é seguro gerir cópias sem um trilho de auditoria ativo.",
            parent=self.window,
        )
        return
    if self._has_unsaved_changes():
        action = messagebox.askyesnocancel(
            "Alterações por guardar",
            "Existem alterações por guardar. Guarde-as antes de abrir a gestão "
            "de cópias? Se escolher Não, as alterações atuais serão descartadas.",
            parent=self.window,
        )
        if action is None:
            return
        if action is True:
            self.enter_data()
            return

    BackupManagerDialog(
        self.window,
        record_path,
        mask_path,
        self.auth_service,
        self.auth_session,
        self.audit_service,
        self._on_backup_restored,
    )


def _on_backup_restored(self: MainWindow) -> None:
    self._active_record_path = None
    self._active_mask_path = None
    self._active_photo_paths = None
    self._saved_form_snapshot = None
    self.regen_comentar()


def _open_user_manager(self: MainWindow) -> None:
    if not self._require_permission(Permission.MANAGE_USERS):
        return
    try:
        if self.audit_service is None:
            raise AuditIntegrityError("Não é seguro gerir contas sem um trilho de auditoria ativo.")
        AccountManagerDialog(
            self.window,
            self.auth_service,
            self.auth_session,
            self.audit_service,
        )
    except (AuthenticationError, AuthorizationError, AuditIntegrityError) as error:
        messagebox.showerror(
            "Gestão de contas indisponível",
            str(error),
            parent=self.window,
        )


def request_close(self: MainWindow, _event=None) -> str:
    if self._pending_mask_submission is not None:
        messagebox.showinfo(
            "Gravação em curso",
            "A máscara está a ser preparada. Aguarde pela conclusão antes de fechar.",
            parent=self.window,
        )
        return "break"
    action = self._ask_unsaved_action()
    if action == "cancel":
        return "break"
    if action == "save" and not self.enter_data():
        return "break"
    self._shutdown_thumbnail_executor()
    try:
        self._record_audit_event("session_ended", result="success")
    except (OSError, ValueError) as error:
        messagebox.showerror(
            "Auditoria indisponível",
            f"A aplicação será encerrada, mas o fim da sessão não pôde ser registado: {error}",
            parent=self.window,
        )
    self.auth_service.logout(self.auth_session)
    self.window.destroy()
    return "break"


def _shutdown_thumbnail_executor(self: MainWindow) -> None:
    if self._session_check_id is not None:
        self.window.after_cancel(self._session_check_id)
        self._session_check_id = None
    self._gallery_generation += 1
    self._discard_gallery_thumbnail_results()
    if self._thumbnail_executor is not None:
        self._thumbnail_executor.shutdown(wait=False, cancel_futures=True)
        self._thumbnail_executor = None
    self._mask_worker.shutdown()
