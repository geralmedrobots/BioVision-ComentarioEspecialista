"""Gestão local de contas para especialistas autorizados."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from security.auth_service import (
    AuthenticatedSession,
    AuthenticationError,
    AuthorizationError,
    AuthService,
    Permission,
    Role,
)
from services.audit_service import AuditResult, AuditService

ROLE_LABELS = {
    Role.ADMINISTRATOR: "Administrador",
    Role.SPECIALIST: "Especialista",
    Role.REVIEWER: "Revisor",
}


def _role_from_label(label: str) -> Role:
    for role, name in ROLE_LABELS.items():
        if label == name:
            return role
    return Role(label)


class AccountManagerDialog:
    """Cria contas, altera perfis, redefine palavras-passe e desativa utilizadores."""

    def __init__(
        self,
        parent: tk.Tk | tk.Toplevel,
        auth_service: AuthService,
        session: AuthenticatedSession,
        audit_service: AuditService,
    ) -> None:
        self.auth_service = auth_service
        self.session = session
        self.audit_service = audit_service
        self.auth_service.require(session, Permission.MANAGE_USERS)
        self.window = tk.Toplevel(parent)
        self.window.title("Gestão de contas BioVision")
        self.window.transient(parent)
        self.window.geometry("760x520")
        self.window.minsize(620, 420)
        self.window.grid_columnconfigure(0, weight=1)
        self.window.grid_rowconfigure(1, weight=1)

        ttk.Label(
            self.window,
            text="Contas locais de especialistas",
            font=("Segoe UI", 14, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=12)
        self.users_table = ttk.Treeview(
            self.window,
            columns=("role", "enabled"),
            show="headings",
            selectmode="browse",
        )
        self.users_table.heading("role", text="Perfil")
        self.users_table.heading("enabled", text="Estado")
        self.users_table.column("role", width=170, stretch=False)
        self.users_table.column("enabled", width=120, stretch=False)
        self.users_table.grid(row=1, column=0, sticky="nsew", padx=14)

        scrollbar = ttk.Scrollbar(
            self.window,
            orient="vertical",
            command=self.users_table.yview,
        )
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.users_table.configure(yscrollcommand=scrollbar.set)
        self.users_table.bind("<<TreeviewSelect>>", self._selection_changed)

        create = ttk.LabelFrame(self.window, text="Criar conta")
        create.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(12, 6))
        create.grid_columnconfigure(1, weight=1)
        ttk.Label(create, text="Identificador").grid(row=0, column=0, padx=8, pady=5)
        self.new_username = ttk.Entry(create)
        self.new_username.grid(row=0, column=1, sticky="ew", padx=8, pady=5)
        ttk.Label(create, text="Palavra-passe inicial").grid(row=1, column=0, padx=8, pady=5)
        self.new_password = ttk.Entry(create, show="•")
        self.new_password.grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        self.new_role = ttk.Combobox(
            create,
            values=tuple(ROLE_LABELS.values()),
            state="readonly",
        )
        self.new_role.set(ROLE_LABELS[Role.SPECIALIST])
        self.new_role.grid(row=0, column=2, rowspan=2, padx=8, pady=5)
        ttk.Button(create, text="Criar", command=self.create_user).grid(
            row=0, column=3, rowspan=2, padx=8, pady=5
        )

        actions = ttk.LabelFrame(self.window, text="Conta selecionada")
        actions.grid(row=3, column=0, columnspan=2, sticky="ew", padx=14, pady=6)
        actions.grid_columnconfigure(2, weight=1)
        ttk.Button(actions, text="Ativar/Desativar", command=self.toggle_enabled).grid(
            row=0, column=0, padx=6, pady=6
        )
        self.role_choice = ttk.Combobox(
            actions,
            values=tuple(ROLE_LABELS.values()),
            state="readonly",
            width=18,
        )
        self.role_choice.grid(row=0, column=1, padx=6, pady=6)
        ttk.Button(actions, text="Alterar perfil", command=self.change_role).grid(
            row=0, column=2, sticky="w", padx=6, pady=6
        )
        self.reset_password = ttk.Entry(actions, show="•", width=26)
        self.reset_password.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=6)
        ttk.Button(
            actions,
            text="Definir nova palavra-passe",
            command=self.change_selected_password,
        ).grid(row=1, column=2, sticky="w", padx=6, pady=6)
        ttk.Button(self.window, text="Fechar", command=self.window.destroy).grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="e",
            padx=14,
            pady=12,
        )
        self.refresh()

    def _selected_user(self) -> tuple[str, Role, bool] | None:
        selection = self.users_table.selection()
        if not selection:
            messagebox.showwarning(
                "Seleção necessária",
                "Selecione uma conta para continuar.",
                parent=self.window,
            )
            return None
        username = selection[0]
        try:
            users = self.auth_service.list_users(self.session)
        except (AuthenticationError, AuthorizationError) as error:
            messagebox.showerror("Acesso indisponível", str(error), parent=self.window)
            return None
        for user in users:
            if user[0] == username:
                return user
        messagebox.showerror(
            "Conta indisponível",
            "Atualize a lista; a conta selecionada já não está disponível.",
            parent=self.window,
        )
        return None

    def refresh(self) -> None:
        self.users_table.delete(*self.users_table.get_children())
        try:
            users = self.auth_service.list_users(self.session)
        except (AuthenticationError, AuthorizationError) as error:
            messagebox.showerror("Acesso indisponível", str(error), parent=self.window)
            return
        for username, role, enabled in users:
            self.users_table.insert(
                "",
                "end",
                iid=username,
                values=(ROLE_LABELS[role], "Ativa" if enabled else "Desativada"),
            )

    def _record_account_event(
        self,
        operation: str,
        target: str,
        result: AuditResult,
    ) -> str | None:
        try:
            self.audit_service.record_event(
                specialist_id=self.session.username,
                record_id=f"account:{target}" if target != "unknown" else "account-management",
                operation=operation,
                previous_revision_id=None,
                new_revision_id=None,
                result=result,
            )
        except (OSError, ValueError) as error:
            return str(error)
        return None

    def _report_operation_failure(
        self,
        title: str,
        operation: str,
        target: str,
        error: Exception,
    ) -> None:
        audit_error = self._record_account_event(
            operation,
            target,
            "failure",
        )
        message = str(error)
        if audit_error:
            message += f" A falha também não pôde ser registada na auditoria: {audit_error}"
        messagebox.showwarning(title, message, parent=self.window)

    def _report_operation_success(self, operation: str, target: str) -> bool:
        audit_error = self._record_account_event(operation, target, "success")
        if audit_error:
            messagebox.showerror(
                "Alteração aplicada; auditoria indisponível",
                "A alteração foi aplicada, mas não foi possível registá-la no "
                f"trilho de auditoria: {audit_error}",
                parent=self.window,
            )
            return False
        return True

    def _begin_operation(self, operation: str, target: str) -> bool:
        audit_error = self._record_account_event(operation, target, "started")
        if not audit_error:
            return True
        messagebox.showerror(
            "Auditoria indisponível",
            f"A alteração da conta foi interrompida antes da gravação. {audit_error}",
            parent=self.window,
        )
        return False

    def _selection_changed(self, _event=None) -> None:
        if not self.users_table.selection():
            return
        user = self._selected_user()
        if user is not None:
            self.role_choice.set(ROLE_LABELS[user[1]])

    def create_user(self) -> None:
        target = self.new_username.get().strip() or "unknown"
        try:
            role = _role_from_label(self.new_role.get())
            if not self._begin_operation("user_creation", target):
                return
            self.auth_service.create_user(
                self.session,
                self.new_username.get(),
                self.new_password.get(),
                role,
            )
        except (AuthenticationError, AuthorizationError, ValueError) as error:
            self._report_operation_failure(
                "Conta não criada",
                "user_creation",
                target,
                error,
            )
            return
        username = self.new_username.get().strip()
        self.new_password.delete(0, tk.END)
        self.new_username.delete(0, tk.END)
        if not self._report_operation_success("user_creation", username):
            self.refresh()
            return
        self.refresh()
        messagebox.showinfo(
            "Conta criada",
            "A conta foi criada. Entregue as credenciais iniciais por um canal seguro.",
            parent=self.window,
        )

    def toggle_enabled(self) -> None:
        user = self._selected_user()
        if user is None:
            return
        operation = "user_enabled" if not user[2] else "user_disabled"
        if not self._begin_operation(operation, user[0]):
            return
        try:
            self.auth_service.set_user_enabled(self.session, user[0], not user[2])
        except (AuthenticationError, AuthorizationError) as error:
            self._report_operation_failure(
                "Estado não alterado",
                "user_enablement",
                user[0],
                error,
            )
            return
        self._report_operation_success(
            operation,
            user[0],
        )
        self.refresh()

    def change_role(self) -> None:
        user = self._selected_user()
        if user is None:
            return
        try:
            role = _role_from_label(self.role_choice.get())
            operation = f"user_role_changed_to_{role.value}"
            if not self._begin_operation(operation, user[0]):
                return
            self.auth_service.set_user_role(
                self.session,
                user[0],
                role,
            )
        except (AuthenticationError, AuthorizationError, ValueError) as error:
            self._report_operation_failure(
                "Perfil não alterado",
                "user_role_change",
                user[0],
                error,
            )
            return
        self._report_operation_success(
            operation,
            user[0],
        )
        self.refresh()

    def change_selected_password(self) -> None:
        user = self._selected_user()
        if user is None:
            return
        if not self._begin_operation("user_password_change", user[0]):
            return
        try:
            self.auth_service.change_password(
                self.session,
                self.reset_password.get(),
                username=user[0],
            )
        except (AuthenticationError, AuthorizationError) as error:
            self._report_operation_failure(
                "Palavra-passe não alterada",
                "user_password_change",
                user[0],
                error,
            )
            return
        self.reset_password.delete(0, tk.END)
        if not self._report_operation_success("user_password_change", user[0]):
            return
        messagebox.showinfo(
            "Palavra-passe alterada",
            "A conta terá de iniciar uma nova sessão com a palavra-passe definida.",
            parent=self.window,
        )
