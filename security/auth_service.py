"""Autenticação local offline e autorização por função."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import tempfile
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from services.json_repository import JsonRepository

_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
_SCRYPT_N = 1 << 14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_LENGTH = 32
_MAX_FAILED_LOGINS = 5
_LOCKOUT_SECONDS = 300


class AuthenticationError(ValueError):
    """Falha de autenticação ou conta indisponível."""


class AuthorizationError(PermissionError):
    """A sessão autenticada não tem autorização para a operação."""


class Role(StrEnum):
    ADMINISTRATOR = "administrator"
    SPECIALIST = "specialist"
    REVIEWER = "reviewer"


class Permission(StrEnum):
    VIEW_RECORDS = "view_records"
    CREATE_RECORDS = "create_records"
    EDIT_ANNOTATIONS = "edit_annotations"
    SUBMIT_RECORDS = "submit_records"
    CREATE_BACKUPS = "create_backups"
    RESTORE_BACKUPS = "restore_backups"
    REASSOCIATE_IMAGES = "reassociate_images"
    MANAGE_USERS = "manage_users"


_ROLE_PERMISSIONS = {
    Role.ADMINISTRATOR: frozenset(Permission),
    Role.SPECIALIST: frozenset(
        {
            Permission.VIEW_RECORDS,
            Permission.CREATE_RECORDS,
            Permission.EDIT_ANNOTATIONS,
            Permission.SUBMIT_RECORDS,
            Permission.CREATE_BACKUPS,
        }
    ),
    Role.REVIEWER: frozenset({Permission.VIEW_RECORDS}),
}


@dataclass(frozen=True)
class AuthenticatedSession:
    """Sessão opaca emitida após validação das credenciais."""

    session_id: str
    username: str
    role: Role
    expires_at: float
    session_generation: int


class AuthService:
    """Armazena credenciais offline e aplica sessões e permissões locais.

    A credencial fica em JSON separado dos registos clínicos. O ficheiro recebe
    permissões restritas POSIX quando disponíveis; no Windows herda a ACL da
    pasta-pai e deve ser protegida pela conta do sistema operativo.
    """

    def __init__(
        self,
        account_path: str | Path,
        *,
        session_timeout_seconds: int = 15 * 60,
        clock=time.monotonic,
    ) -> None:
        if session_timeout_seconds < 60:
            raise ValueError("A sessão tem de durar pelo menos 60 segundos.")
        self.account_path = Path(account_path)
        self.session_timeout_seconds = session_timeout_seconds
        self._clock = clock
        self._sessions: dict[str, AuthenticatedSession] = {}

    @staticmethod
    def _validate_username(username: str) -> str:
        normalized = username.strip()
        if not _USERNAME_PATTERN.fullmatch(normalized):
            raise AuthenticationError(
                "O identificador deve ter 3 a 64 caracteres alfanuméricos, "
                "pontos, hífenes ou underscores."
            )
        return normalized

    @staticmethod
    def _validate_password(password: str) -> None:
        if len(password) < 12:
            raise AuthenticationError("A palavra-passe deve ter pelo menos 12 caracteres.")
        if len(password.encode("utf-8")) > 1024:
            raise AuthenticationError("A palavra-passe excede o tamanho permitido.")

    @staticmethod
    def _derive(password: str, salt: bytes) -> bytes:
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_SCRYPT_LENGTH,
            maxmem=64 * 1024 * 1024,
        )

    def _load_unlocked(self) -> dict[str, Any]:
        if not self.account_path.exists():
            return {"version": 1, "users": {}}
        try:
            value = json.loads(self.account_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AuthenticationError("A base local de contas não pode ser lida.") from error
        if (
            not isinstance(value, dict)
            or value.get("version") != 1
            or not isinstance(value.get("users"), dict)
        ):
            raise AuthenticationError("A base local de contas tem um formato inválido.")
        for key, user in value["users"].items():
            if (
                not isinstance(key, str)
                or not isinstance(user, dict)
                or not isinstance(user.get("username"), str)
                or user["username"].casefold() != key
                or not isinstance(user.get("salt"), str)
                or not isinstance(user.get("password_hash"), str)
                or type(user.get("failed_attempts")) is not int
                or user["failed_attempts"] < 0
                or type(user.get("session_generation")) is not int
                or user["session_generation"] < 0
                or not isinstance(user.get("locked_until"), (int, float))
                or not math.isfinite(user["locked_until"])
                or type(user.get("enabled")) is not bool
                or user.get("role") not in {role.value for role in Role}
            ):
                raise AuthenticationError("A base local de contas contém dados inválidos.")
            try:
                salt = base64.b64decode(user["salt"], validate=True)
                password_hash = base64.b64decode(user["password_hash"], validate=True)
            except (ValueError, TypeError) as error:
                raise AuthenticationError(
                    "A base local de contas contém credenciais inválidas."
                ) from error
            if len(salt) != 16 or len(password_hash) != _SCRYPT_LENGTH:
                raise AuthenticationError("A base local de contas contém credenciais inválidas.")
        return value

    def _write_unlocked(self, data: dict[str, Any]) -> None:
        temporary_path: Path | None = None
        try:
            self.account_path.parent.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                self.account_path.parent.chmod(0o700)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.account_path.parent,
                prefix=f".{self.account_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = Path(file.name)
                json.dump(data, file, ensure_ascii=True, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            if os.name != "nt":
                temporary_path.chmod(0o600)
            os.replace(temporary_path, self.account_path)
        except (OSError, TypeError, ValueError) as error:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise AuthenticationError("Não foi possível guardar a base local de contas.") from error

    def _with_lock(self):
        self.account_path.parent.mkdir(parents=True, exist_ok=True)
        return JsonRepository._exclusive_lock(self.account_path)

    def is_provisioned(self) -> bool:
        with self._with_lock():
            return bool(self._load_unlocked()["users"])

    def provision_initial_administrator(self, username: str, password: str) -> None:
        normalized = self._validate_username(username)
        self._validate_password(password)
        with self._with_lock():
            data = self._load_unlocked()
            if data["users"]:
                raise AuthenticationError("A conta inicial já foi criada.")
            data["users"][normalized.casefold()] = self._new_user(
                normalized,
                password,
                Role.ADMINISTRATOR,
            )
            self._write_unlocked(data)

    def _new_user(self, username: str, password: str, role: Role) -> dict[str, Any]:
        salt = secrets.token_bytes(16)
        return {
            "username": username,
            "salt": base64.b64encode(salt).decode("ascii"),
            "password_hash": base64.b64encode(self._derive(password, salt)).decode("ascii"),
            "role": role.value,
            "enabled": True,
            "failed_attempts": 0,
            "locked_until": 0.0,
            "session_generation": 0,
        }

    def authenticate(self, username: str, password: str) -> AuthenticatedSession:
        normalized = username.strip()
        key = normalized.casefold()
        generic_error = AuthenticationError("Identificador ou palavra-passe inválidos.")
        with self._with_lock():
            data = self._load_unlocked()
            user = data["users"].get(key)
            now = self._clock()
            if user is None:
                salt = b"\0" * 16
                self._derive(password, salt)
                raise generic_error
            if not user["enabled"] or user["locked_until"] > now:
                self._derive(password, base64.b64decode(user["salt"]))
                raise generic_error
            salt = base64.b64decode(user["salt"])
            candidate = self._derive(password, salt)
            expected = base64.b64decode(user["password_hash"])
            if not hmac.compare_digest(candidate, expected):
                user["failed_attempts"] += 1
                if user["failed_attempts"] >= _MAX_FAILED_LOGINS:
                    user["locked_until"] = now + _LOCKOUT_SECONDS
                    user["failed_attempts"] = 0
                self._write_unlocked(data)
                raise generic_error
            user["failed_attempts"] = 0
            user["locked_until"] = 0.0
            self._write_unlocked(data)
            role = Role(user["role"])
            session = AuthenticatedSession(
                session_id=secrets.token_urlsafe(32),
                username=user["username"],
                role=role,
                expires_at=now + self.session_timeout_seconds,
                session_generation=user["session_generation"],
            )
            self._sessions[session.session_id] = session
            return session

    def create_user(
        self,
        session: AuthenticatedSession,
        username: str,
        password: str,
        role: Role,
    ) -> None:
        self.require(session, Permission.MANAGE_USERS)
        normalized = self._validate_username(username)
        self._validate_password(password)
        if not isinstance(role, Role):
            raise AuthenticationError("O perfil de utilizador não é válido.")
        with self._with_lock():
            data = self._load_unlocked()
            key = normalized.casefold()
            if key in data["users"]:
                raise AuthenticationError("Já existe uma conta com esse identificador.")
            data["users"][key] = self._new_user(normalized, password, role)
            self._write_unlocked(data)

    def list_users(self, session: AuthenticatedSession) -> tuple[tuple[str, Role, bool], ...]:
        self.require(session, Permission.MANAGE_USERS)
        with self._with_lock():
            users = self._load_unlocked()["users"]
        return tuple(
            sorted(
                (
                    user["username"],
                    Role(user["role"]),
                    user["enabled"],
                )
                for user in users.values()
            )
        )

    def set_user_enabled(
        self,
        session: AuthenticatedSession,
        username: str,
        enabled: bool,
    ) -> None:
        self.require(session, Permission.MANAGE_USERS)
        if type(enabled) is not bool:
            raise AuthenticationError("O estado da conta não é válido.")
        key = username.casefold()
        with self._with_lock():
            data = self._load_unlocked()
            user = data["users"].get(key)
            if user is None:
                raise AuthenticationError("A conta selecionada não existe.")
            if not enabled and user["role"] == Role.ADMINISTRATOR.value:
                enabled_admins = sum(
                    item["enabled"] and item["role"] == Role.ADMINISTRATOR.value
                    for item in data["users"].values()
                )
                if enabled_admins <= 1:
                    raise AuthenticationError(
                        "A última conta de administração não pode ser desativada."
                    )
            user["enabled"] = bool(enabled)
            user["session_generation"] += 1
            self._write_unlocked(data)

    def set_user_role(
        self,
        session: AuthenticatedSession,
        username: str,
        role: Role,
    ) -> None:
        self.require(session, Permission.MANAGE_USERS)
        if not isinstance(role, Role):
            raise AuthenticationError("O perfil de utilizador não é válido.")
        with self._with_lock():
            data = self._load_unlocked()
            user = data["users"].get(username.casefold())
            if user is None:
                raise AuthenticationError("A conta selecionada não existe.")
            if (
                user["enabled"]
                and user["role"] == Role.ADMINISTRATOR.value
                and role is not Role.ADMINISTRATOR
            ):
                enabled_admins = sum(
                    item["enabled"] and item["role"] == Role.ADMINISTRATOR.value
                    for item in data["users"].values()
                )
                if enabled_admins <= 1:
                    raise AuthenticationError(
                        "A última conta de administração não pode perder esse perfil."
                    )
            user["role"] = role.value
            user["session_generation"] += 1
            self._write_unlocked(data)

    def change_password(
        self,
        session: AuthenticatedSession,
        password: str,
        *,
        username: str | None = None,
    ) -> None:
        target = session.username if username is None else username
        if target.casefold() != session.username.casefold():
            self.require(session, Permission.MANAGE_USERS)
        self._validate_password(password)
        with self._with_lock():
            data = self._load_unlocked()
            user = data["users"].get(target.casefold())
            if user is None:
                raise AuthenticationError("A conta selecionada não existe.")
            updated = self._new_user(user["username"], password, Role(user["role"]))
            updated["session_generation"] = user["session_generation"] + 1
            user.update(updated)
            self._write_unlocked(data)

    def require(
        self,
        session: AuthenticatedSession,
        permission: Permission,
    ) -> AuthenticatedSession:
        active = self._sessions.get(session.session_id)
        now = self._clock()
        if active != session or active is None or active.expires_at <= now:
            self._sessions.pop(session.session_id, None)
            raise AuthorizationError("A sessão expirou; volte a autenticar-se.")
        with self._with_lock():
            user = self._load_unlocked()["users"].get(active.username.casefold())
        if (
            user is None
            or not user["enabled"]
            or user["role"] != active.role.value
            or user["session_generation"] != active.session_generation
        ):
            self._sessions.pop(session.session_id, None)
            raise AuthorizationError("A conta foi desativada ou o perfil foi alterado.")
        if permission not in _ROLE_PERMISSIONS[active.role]:
            raise AuthorizationError("O perfil não está autorizado a executar esta operação.")
        return active

    def logout(self, session: AuthenticatedSession) -> None:
        self._sessions.pop(session.session_id, None)
