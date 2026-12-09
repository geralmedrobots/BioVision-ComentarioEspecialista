"""Trilho de auditoria clínico append-only e detetável por hash encadeado."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, TypedDict

from services.json_repository import JsonRepository

AuditResult = Literal["started", "success", "failure"]
_GENESIS_HASH = "0" * 64


class AuditIntegrityError(OSError):
    """O trilho de auditoria está incompleto ou foi alterado."""


class AuditEvent(TypedDict):
    event_id: str
    specialist_id: str
    record_id: str
    timestamp: str
    operation: str
    previous_revision_id: str | None
    new_revision_id: str | None
    result: AuditResult
    previous_hash: str
    event_hash: str


class AuditService:
    """Persiste eventos sem guardar valores clínicos ou texto dos comentários.

    O encadeamento deteta alterações acidentais e adulteração sem recalcular a
    cadeia. Não constitui resistência criptográfica contra utilizadores com
    privilégios para substituir simultaneamente o ficheiro e o seu conteúdo.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._checkpoint_path = self.path.with_name(self.path.name + ".head")
        self._verified_stat: tuple[int, int, int, int, int] | None = None
        self._event_ids: set[str] = set()
        self._head = _GENESIS_HASH

    def _stat_signature(self) -> tuple[int, int, int, int, int] | None:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return None
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

    def _refresh_unlocked(self, *, force: bool = False) -> None:
        signature = self._stat_signature()
        if not force and signature == self._verified_stat:
            if signature is None and (self._event_ids or self._checkpoint_path.exists()):
                raise AuditIntegrityError("O ficheiro de auditoria desapareceu.")
            return
        checkpoint = self._read_checkpoint()
        observed: dict[int, str] = {}
        anchors = {len(self._event_ids)}
        if checkpoint is not None:
            anchors.add(checkpoint[0])
        event_ids: set[str] = set()
        head = _GENESIS_HASH
        if signature is not None:
            for index, (event_id, event) in enumerate(self._iter_events_unlocked(), start=1):
                if event_id in event_ids:
                    raise AuditIntegrityError("O trilho contém um identificador duplicado.")
                event_ids.add(event_id)
                head = event["event_hash"]
                if index in anchors:
                    observed[index] = head
        if checkpoint is not None and observed.get(checkpoint[0]) != checkpoint[1]:
            raise AuditIntegrityError("O trilho já não corresponde ao ponto de controlo.")
        if self._stat_signature() != signature:
            raise AuditIntegrityError("O ficheiro de auditoria foi alterado durante a leitura.")
        if self._event_ids:
            old_length = len(self._event_ids)
            if observed.get(old_length) != self._head:
                raise AuditIntegrityError(
                    "O histórico de auditoria anteriormente verificado mudou."
                )
        self._event_ids = event_ids
        self._head = head
        self._verified_stat = signature

    def _read_checkpoint(self) -> tuple[int, str] | None:
        try:
            checkpoint = json.loads(self._checkpoint_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None  # Trilhos anteriores à introdução do ponto de controlo.
        except (OSError, ValueError) as error:
            raise AuditIntegrityError("Não foi possível ler o ponto de controlo.") from error
        if not isinstance(checkpoint, dict):
            raise AuditIntegrityError("O ponto de controlo da auditoria é inválido.")
        count = checkpoint.get("count")
        head = checkpoint.get("head")
        if type(count) is not int or count < 1 or not isinstance(head, str):
            raise AuditIntegrityError("O ponto de controlo da auditoria é inválido.")
        return count, head

    def _write_checkpoint(self) -> None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", prefix=".biovision-audit-", dir=self.path.parent, delete=False
            ) as file:
                temporary = Path(file.name)
                file.write(self._canonical({"count": len(self._event_ids), "head": self._head}))
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self._checkpoint_path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _canonical(event: dict[str, object]) -> bytes:
        return json.dumps(
            event,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    @classmethod
    def _event_hash(cls, event: dict[str, object]) -> str:
        return hashlib.sha256(cls._canonical(event)).hexdigest()

    def _iter_events_unlocked(self) -> Iterator[tuple[str, AuditEvent]]:
        try:
            with self.path.open(encoding="utf-8", newline="") as file:
                yield from self._validate_events(file)
        except (OSError, UnicodeDecodeError) as error:
            if isinstance(error, AuditIntegrityError):
                raise
            raise AuditIntegrityError("Não foi possível ler o trilho de auditoria.") from error

    def _validate_events(self, lines: Iterator[str]) -> Iterator[tuple[str, AuditEvent]]:
        previous_hash = _GENESIS_HASH
        required_fields = {
            "event_id",
            "specialist_id",
            "record_id",
            "timestamp",
            "operation",
            "previous_revision_id",
            "new_revision_id",
            "result",
            "previous_hash",
            "event_hash",
        }
        try:
            for line in lines:
                if not line.endswith("\n"):
                    raise AuditIntegrityError("O último evento de auditoria está incompleto.")
                raw = json.loads(line)
                if not isinstance(raw, dict) or set(raw) != required_fields:
                    raise ValueError("invalid event shape")
                if raw["previous_hash"] != previous_hash:
                    raise ValueError("invalid chain")
                event_hash = raw.pop("event_hash")
                if not isinstance(event_hash, str) or self._event_hash(raw) != event_hash:
                    raise ValueError("invalid event checksum")
                if raw["result"] not in {"started", "success", "failure"}:
                    raise ValueError("invalid result")
                if not isinstance(raw["specialist_id"], str) or not raw["specialist_id"]:
                    raise ValueError("invalid specialist")
                if not isinstance(raw["record_id"], str) or not raw["record_id"]:
                    raise ValueError("invalid record")
                if not isinstance(raw["operation"], str) or not raw["operation"]:
                    raise ValueError("invalid operation")
                if raw["previous_revision_id"] is not None and not isinstance(
                    raw["previous_revision_id"], str
                ):
                    raise ValueError("invalid previous revision")
                if raw["new_revision_id"] is not None and not isinstance(
                    raw["new_revision_id"], str
                ):
                    raise ValueError("invalid new revision")
                event_id = str(uuid.UUID(raw["event_id"]))
                timestamp = datetime.fromisoformat(raw["timestamp"])
                if timestamp.tzinfo is None:
                    raise ValueError("timestamp has no timezone")
                event: AuditEvent = {
                    "event_id": raw["event_id"],
                    "specialist_id": raw["specialist_id"],
                    "record_id": raw["record_id"],
                    "timestamp": raw["timestamp"],
                    "operation": raw["operation"],
                    "previous_revision_id": raw["previous_revision_id"],
                    "new_revision_id": raw["new_revision_id"],
                    "result": raw["result"],
                    "previous_hash": raw["previous_hash"],
                    "event_hash": event_hash,
                }
                previous_hash = event_hash
                yield event_id, event
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise AuditIntegrityError(
                "O trilho de auditoria está incompleto ou não passou a verificação de integridade."
            ) from error

    def verify(self) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with JsonRepository._exclusive_lock(self.path):
            self._refresh_unlocked(force=True)
            if self._event_ids:
                self._write_checkpoint()
            return len(self._event_ids)

    def record_event(
        self,
        *,
        specialist_id: str,
        record_id: str,
        operation: str,
        previous_revision_id: str | None,
        new_revision_id: str | None,
        result: AuditResult,
        event_id: str | None = None,
    ) -> AuditEvent:
        if not specialist_id.strip() or not record_id.strip() or not operation.strip():
            raise ValueError("Os identificadores do evento de auditoria são obrigatórios.")
        if result not in {"started", "success", "failure"}:
            raise ValueError("O resultado do evento de auditoria não é válido.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with JsonRepository._exclusive_lock(self.path):
            self._refresh_unlocked()
            previous_hash = self._head
            event_id = str(uuid.UUID(event_id)) if event_id is not None else str(uuid.uuid4())
            body: dict[str, object] = {
                "event_id": event_id,
                "specialist_id": specialist_id,
                "record_id": record_id,
                "operation": operation,
                "previous_revision_id": previous_revision_id,
                "new_revision_id": new_revision_id,
                "result": result,
            }
            if event_id in self._event_ids:
                existing = next(
                    (
                        event
                        for stored_id, event in self._iter_events_unlocked()
                        if stored_id == event_id
                    ),
                    None,
                )
                if existing is None:
                    raise AuditIntegrityError("O evento verificado desapareceu do trilho.")
                stored = dict(existing)
                stored["event_id"] = event_id
                if any(stored[key] != value for key, value in body.items()):
                    raise AuditIntegrityError(
                        "O identificador de auditoria já está associado a outro evento."
                    )
                # Uma tentativa anterior pode ter falhado no fsync após escrever a linha.
                with self.path.open("rb+") as file:
                    os.fsync(file.fileno())
                self._write_checkpoint()
                return existing.copy()
            timestamp = datetime.now(timezone.utc).isoformat()
            body.update(timestamp=timestamp, previous_hash=previous_hash)
            event_hash = self._event_hash(body)
            line = self._canonical({**body, "event_hash": event_hash}) + b"\n"
            try:
                if os.name != "nt" and self.path.exists():
                    self.path.chmod(0o600)
                descriptor = os.open(
                    self.path,
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                    0o600,
                )
                with os.fdopen(descriptor, "ab") as file:
                    file.write(line)
                    file.flush()
                    os.fsync(file.fileno())
            except OSError as error:
                self._verified_stat = None
                raise AuditIntegrityError(
                    "Não foi possível guardar o evento de auditoria."
                ) from error
            event: AuditEvent = {
                "event_id": event_id,
                "specialist_id": specialist_id,
                "record_id": record_id,
                "timestamp": timestamp,
                "operation": operation,
                "previous_revision_id": previous_revision_id,
                "new_revision_id": new_revision_id,
                "result": result,
                "previous_hash": previous_hash,
                "event_hash": event_hash,
            }
            self._event_ids.add(event_id)
            self._head = event_hash
            self._verified_stat = self._stat_signature()
            self._write_checkpoint()
            return event.copy()
