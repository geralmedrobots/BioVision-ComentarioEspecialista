"""Persistência JSON compatível, atómica e com cópia de segurança."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class JsonRepositoryError(OSError):
    """Erro explícito de leitura, validação ou gravação de JSON."""


class RecordConflictError(JsonRepositoryError):
    """O registo foi alterado por outro processo desde que foi aberto."""


class JsonRepository:
    """Lê e atualiza registos JSON preservando chaves desconhecidas."""

    @staticmethod
    def fingerprint(path: str | Path) -> str | None:
        """Calcula a impressão digital do ficheiro ou devolve None se não existir."""
        target = Path(path)
        try:
            return hashlib.sha256(target.read_bytes()).hexdigest()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise JsonRepositoryError("Não foi possível verificar a versão do registo.") from exc

    @staticmethod
    @contextmanager
    def _exclusive_lock(target: Path):
        """Serializa gravações entre instâncias neste sistema operativo."""
        lock_path = target.with_suffix(target.suffix + ".lock")
        try:
            lock_file_context = lock_path.open("a+b")
        except OSError as exc:
            raise JsonRepositoryError(
                "Não foi possível obter acesso exclusivo ao registo."
            ) from exc
        with lock_file_context as lock_file:
            if lock_file.seek(0, os.SEEK_END) == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl  # type: ignore[attr-defined]

                    fcntl.flock(  # type: ignore[attr-defined]
                        lock_file.fileno(),
                        fcntl.LOCK_EX,  # type: ignore[attr-defined]
                    )
            except OSError as exc:
                raise JsonRepositoryError(
                    "Não foi possível obter acesso exclusivo ao registo."
                ) from exc
            try:
                yield
            finally:
                lock_file.seek(0)
                if os.name == "nt":
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(  # type: ignore[attr-defined]
                        lock_file.fileno(),
                        fcntl.LOCK_UN,  # type: ignore[attr-defined]
                    )

    def load(self, path: str | Path) -> dict[str, Any]:
        target = Path(path)
        try:
            with target.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            backup = target.with_suffix(target.suffix + ".bak")
            hint = " Existe uma cópia de segurança disponível." if backup.is_file() else ""
            raise JsonRepositoryError(f"Não foi possível ler o registo JSON.{hint}") from exc
        if not isinstance(data, dict):
            raise JsonRepositoryError("O registo JSON tem de conter um objeto.")
        return data

    def save(self, path: str | Path, updates: Mapping[str, Any]) -> None:
        """Atualiza ou cria um objeto JSON através de substituição atómica."""
        target = Path(path)
        self._save_locked(target, updates, check_fingerprint=False)

    def save_if_unchanged(
        self,
        path: str | Path,
        updates: Mapping[str, Any],
        expected_fingerprint: str | None,
    ) -> None:
        """Grava apenas se a versão do registo não mudou desde a leitura."""
        target = Path(path)
        self._save_locked(
            target,
            updates,
            check_fingerprint=True,
            expected_fingerprint=expected_fingerprint,
        )

    def serialize_updates(
        self,
        path: str | Path,
        updates: Mapping[str, Any],
    ) -> bytes:
        """Serializa uma atualização sem alterar ficheiros no disco."""
        target = Path(path)
        current = self.load(target) if target.is_file() else {}
        current.update(updates)
        try:
            return (json.dumps(current, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise JsonRepositoryError("Os dados do registo não podem ser serializados.") from exc

    def _save_locked(
        self,
        target: Path,
        updates: Mapping[str, Any],
        check_fingerprint: bool,
        expected_fingerprint: str | None = None,
    ) -> None:
        with self._exclusive_lock(target):
            current_fingerprint = self.fingerprint(target)
            if check_fingerprint and current_fingerprint != expected_fingerprint:
                raise RecordConflictError(
                    "O registo foi alterado desde que foi aberto. "
                    "Reabra-o e reveja as alterações antes de voltar a guardar."
                )
            self._save_unlocked(target, updates)

    def _save_unlocked(self, target: Path, updates: Mapping[str, Any]) -> None:
        exists = target.is_file()
        current = self.load(target) if exists else {}
        current.update(updates)
        backup = target.with_suffix(target.suffix + ".bak")
        temporary_path: Path | None = None
        try:
            if exists:
                self._replace_backup(target, backup)

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(current, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, target)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise JsonRepositoryError("Não foi possível guardar o registo selecionado.") from exc

    @staticmethod
    def _replace_backup(target: Path, backup: Path) -> None:
        """Substitui a cópia .bak atomicamente apenas por um JSON válido."""
        temporary_path: Path | None = None
        try:
            original = target.read_bytes()
            if not isinstance(json.loads(original), dict):
                raise ValueError("O registo existente não é um objeto JSON.")
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=target.parent,
                prefix=f".{backup.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(original)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, backup)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise JsonRepositoryError(
                "Não foi possível preservar a cópia de segurança anterior."
            ) from exc

    def recover_from_backup(self, path: str | Path) -> dict[str, Any]:
        """Lê explicitamente a cópia .bak sem substituir silenciosamente o original."""
        target = Path(path)
        backup = target.with_suffix(target.suffix + ".bak")
        return self.load(backup)

    def restore_from_backup(self, path: str | Path) -> dict[str, Any]:
        """Restaura uma cópia .bak validada após confirmação explícita do utilizador."""
        target = Path(path)
        backup_data = self.recover_from_backup(target)
        temporary_path: Path | None = None
        damaged_copy: Path | None = None
        try:
            if target.is_file():
                descriptor, name = tempfile.mkstemp(
                    dir=target.parent,
                    prefix=f".{target.name}.",
                    suffix=".corrupt",
                )
                os.close(descriptor)
                damaged_copy = Path(name)
                shutil.copyfile(target, damaged_copy)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".restore.tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(backup_data, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, target)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise JsonRepositoryError("Não foi possível restaurar a cópia de segurança.") from exc
        return backup_data
