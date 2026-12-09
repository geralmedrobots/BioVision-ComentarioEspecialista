"""Provisionamento inicial e autenticação offline de especialistas."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from security.auth_service import AuthenticatedSession, AuthenticationError, AuthService
from services.audit_service import AuditResult, AuditService


def default_account_path() -> Path:
    """Local separado dos conjuntos clínicos para a base de contas da instalação."""
    import os

    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return root / "BioVision" / "accounts.json"


class LoginDialog:
    """Modal de login com provisionamento explícito do primeiro administrador."""

    def __init__(
        self,
        parent: tk.Tk,
        auth_service: AuthService,
        audit_service: AuditService | None = None,
    ) -> None:
        self.auth_service = auth_service
        self.audit_service = audit_service or AuditService(
            auth_service.account_path.parent / ".biovision-auth-audit.jsonl"
        )
        self.result: AuthenticatedSession | None = None
        self.window = tk.Toplevel(parent)
        self.window.title("Autenticação BioVision")
        self.window.resizable(False, False)
        if parent.winfo_viewable():
            self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)
        self.window.grid_columnconfigure(1, weight=1)

        try:
            self.audit_service.verify()
            provisioned = self.auth_service.is_provisioned()
        except (AuthenticationError, OSError):
            self.window.destroy()
            raise

        title = "Configuração inicial" if not provisioned else "Iniciar sessão"
        ttk.Label(
            self.window,
            text=title,
            font=("Segoe UI", 15, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=20, pady=(18, 12))
        if not provisioned:
            ttk.Label(
                self.window,
                text=(
                    "Crie a primeira conta de administração. Não existe palavra-passe predefinida."
                ),
                wraplength=380,
            ).grid(row=1, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 10))
            first_row = 2
        else:
            first_row = 1

        ttk.Label(self.window, text="Especialista").grid(
            row=first_row, column=0, sticky="w", padx=(20, 8), pady=5
        )
        self.username = ttk.Entry(self.window, width=32)
        self.username.grid(row=first_row, column=1, sticky="ew", padx=(0, 20), pady=5)
        ttk.Label(self.window, text="Palavra-passe").grid(
            row=first_row + 1, column=0, sticky="w", padx=(20, 8), pady=5
        )
        self.password = ttk.Entry(self.window, width=32, show="•")
        self.password.grid(row=first_row + 1, column=1, sticky="ew", padx=(0, 20), pady=5)
        self.confirm_password: ttk.Entry | None = None
        if not provisioned:
            ttk.Label(self.window, text="Confirmar palavra-passe").grid(
                row=first_row + 2, column=0, sticky="w", padx=(20, 8), pady=5
            )
            self.confirm_password = ttk.Entry(self.window, width=32, show="•")
            self.confirm_password.grid(
                row=first_row + 2,
                column=1,
                sticky="ew",
                padx=(0, 20),
                pady=5,
            )
        button_row = first_row + (3 if not provisioned else 2)
        buttons = ttk.Frame(self.window)
        buttons.grid(row=button_row, column=0, columnspan=2, sticky="e", padx=20, pady=16)
        ttk.Button(buttons, text="Cancelar", command=self.cancel).grid(row=0, column=0, padx=6)
        ttk.Button(buttons, text="Continuar", command=self.authenticate).grid(row=0, column=1)
        self.password.bind("<Return>", lambda _event: self.authenticate())
        self.window.bind("<Escape>", lambda _event: self.cancel())
        self.window.grab_set()
        self.username.focus_set()

    def show(self) -> AuthenticatedSession | None:
        self.window.wait_window()
        return self.result

    def authenticate(self) -> None:
        username = self.username.get()
        password = self.password.get()
        if self.confirm_password is not None:
            if password != self.confirm_password.get():
                messagebox.showwarning(
                    "Palavras-passe diferentes",
                    "Confirme que as palavras-passe são iguais.",
                    parent=self.window,
                )
                self.confirm_password.focus_set()
                return
            try:
                self.auth_service.provision_initial_administrator(username, password)
            except AuthenticationError as error:
                messagebox.showwarning(
                    "Configuração não concluída",
                    str(error),
                    parent=self.window,
                )
                return
            try:
                self._record_authentication_event(
                    username,
                    "administrator_provisioned",
                    "success",
                )
            except (OSError, ValueError) as error:
                messagebox.showerror(
                    "Auditoria indisponível",
                    "A conta inicial foi criada, mas o evento não pôde ser "
                    f"registado. Não inicie sessão até resolver o problema: {error}",
                    parent=self.window,
                )
                return
            self.confirm_password = None
        try:
            self.result = self.auth_service.authenticate(username, password)
        except AuthenticationError:
            self.password.delete(0, tk.END)
            try:
                self._record_authentication_event(
                    username,
                    "authentication_failed",
                    "failure",
                )
            except (OSError, ValueError) as error:
                messagebox.showerror(
                    "Auditoria indisponível",
                    "A tentativa foi recusada, mas não foi possível registar "
                    f"o evento de segurança: {error}",
                    parent=self.window,
                )
                return
            messagebox.showwarning(
                "Acesso não autorizado",
                "Não foi possível iniciar sessão. Verifique as credenciais ou contacte "
                "a pessoa administradora.",
                parent=self.window,
            )
            self.password.focus_set()
            return
        try:
            self._record_authentication_event(
                self.result.username,
                "authentication_succeeded",
                "success",
            )
        except (OSError, ValueError) as error:
            self.auth_service.logout(self.result)
            self.result = None
            messagebox.showerror(
                "Auditoria indisponível",
                "A sessão não foi iniciada porque não foi possível registar "
                f"a autenticação: {error}",
                parent=self.window,
            )
            return
        self.window.destroy()

    def _record_authentication_event(
        self,
        username: str,
        operation: str,
        result: AuditResult,
    ) -> None:
        self.audit_service.record_event(
            specialist_id=username.strip()[:64] or "unknown",
            record_id="authentication",
            operation=operation,
            previous_revision_id=None,
            new_revision_id=None,
            result=result,
        )

    def cancel(self) -> None:
        self.result = None
        self.window.destroy()
