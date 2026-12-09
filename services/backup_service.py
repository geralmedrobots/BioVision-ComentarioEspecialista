"""Cópias de segurança versionadas de revisões clínicas JSON/PNG."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from security.auth_service import (
    AuthenticatedSession,
    AuthService,
    Permission,
)
from services.audit_outbox import build_submission_events, deliver_submission_events
from services.audit_service import AuditService
from services.json_repository import JsonRepository
from services.mask_service import validate_mask_file
from services.transaction_service import (
    FileTransactionCommittedError,
    audit_outbox_path,
    commit_files,
    transaction_journal_path,
)


class BackupError(OSError):
    """Falha na criação, validação ou restauração de uma cópia de segurança."""


@dataclass(frozen=True)
class RevisionBackup:
    """Revisão clínica validada e respetivos artefactos imutáveis."""

    revision_id: str
    directory: Path
    created_at: datetime
    record_path: Path
    mask_path: Path


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _backup_root(record_path: Path, root: str | Path | None) -> Path:
    if root is not None:
        return Path(root)
    return record_path.parent / ".biovision_backups" / record_path.name


def _read_valid_revision(directory: Path, record_name: str) -> RevisionBackup:
    try:
        manifest = json.loads((directory / "revision.json").read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("version") != 1
            or manifest.get("record_name") != record_name
            or manifest.get("status") != "complete"
        ):
            raise ValueError("invalid revision metadata")
        revision_id = manifest["revision_id"]
        record_name_in_manifest = manifest["record_file"]
        mask_name_in_manifest = manifest["mask_file"]
        expected_mask_name = record_name.removesuffix(".json") + "_mixed_roi.png"
        if (
            not isinstance(revision_id, str)
            or directory.name != revision_id
            or record_name_in_manifest != record_name
            or mask_name_in_manifest != expected_mask_name
        ):
            raise ValueError("invalid revision identity")
        record = directory / record_name_in_manifest
        mask = directory / mask_name_in_manifest
        record_bytes = record.read_bytes()
        mask_bytes = mask.read_bytes()
        if (
            _digest(record_bytes) != manifest["record_sha256"]
            or _digest(mask_bytes) != manifest["mask_sha256"]
        ):
            raise ValueError("revision integrity check failed")
        if not isinstance(json.loads(record_bytes), dict):
            raise ValueError("record is not a JSON object")
        validate_mask_file(mask)
        created_at = datetime.fromisoformat(manifest["created_at"])
        if created_at.tzinfo is None:
            raise ValueError("revision timestamp has no timezone")
        return RevisionBackup(revision_id, directory, created_at, record, mask)
    except (
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        raise BackupError("A cópia de segurança está incompleta ou danificada.") from exc


def list_valid_backups(
    record_path: str | Path,
    *,
    backup_root: str | Path | None = None,
) -> list[RevisionBackup]:
    """Lista apenas revisões cujo JSON, máscara e hashes são íntegros."""
    record = Path(record_path)
    root = _backup_root(record, backup_root)
    if not root.exists():
        return []
    try:
        candidates = [
            _read_valid_revision(path, record.name)
            for path in root.iterdir()
            if path.is_dir() and not path.name.startswith(".pending-")
        ]
    except OSError as exc:
        raise BackupError("Não foi possível consultar as cópias de segurança.") from exc
    return sorted(candidates, key=lambda backup: backup.created_at, reverse=True)


def create_revision_backup(
    record_path: str | Path,
    mask_path: str | Path,
    *,
    backup_root: str | Path | None = None,
    max_backups: int = 20,
    retention_days: int | None = 365,
    now: datetime | None = None,
    authorization: tuple[AuthService, AuthenticatedSession] | None = None,
) -> RevisionBackup:
    """Cria um backup consistente sob os mesmos bloqueios usados nas submissões."""
    record = Path(record_path)
    mask = Path(mask_path)
    with ExitStack() as locks:
        for target in sorted((record, mask), key=str):
            locks.enter_context(JsonRepository._exclusive_lock(target))
        if authorization is not None:
            auth_service, session = authorization
            auth_service.require(session, Permission.CREATE_BACKUPS)
        return _create_revision_backup_locked(
            record,
            mask,
            backup_root=backup_root,
            max_backups=max_backups,
            retention_days=retention_days,
            now=now,
        )


def _create_revision_backup_locked(
    record_path: str | Path,
    mask_path: str | Path,
    *,
    backup_root: str | Path | None = None,
    max_backups: int = 20,
    retention_days: int | None = 365,
    now: datetime | None = None,
) -> RevisionBackup:
    """Cria e valida um backup JSON/máscara antes de aplicar retenção."""
    record = Path(record_path)
    mask = Path(mask_path)
    if (
        record.parent.resolve() != mask.parent.resolve()
        or not record.name.lower().endswith(".json")
        or mask.name != record.name.removesuffix(".json") + "_mixed_roi.png"
    ):
        raise BackupError("Os ficheiros não formam um par de revisão BioVision.")
    if max_backups < 1 or (retention_days is not None and retention_days < 0):
        raise ValueError("A política de retenção tem valores inválidos.")

    try:
        JsonRepository().load(record)
        validate_mask_file(mask)
        record_bytes = record.read_bytes()
        mask_bytes = mask.read_bytes()
    except (OSError, ValueError) as exc:
        raise BackupError("A revisão atual não é válida para cópia de segurança.") from exc

    created_at = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        raise ValueError("A data da cópia de segurança tem de incluir fuso horário.")
    created_at = created_at.astimezone(timezone.utc)
    root = _backup_root(record, backup_root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    revision_id = uuid.uuid4().hex
    temporary_directory = Path(tempfile.mkdtemp(prefix=".pending-", dir=root))
    final_directory = root / revision_id
    record_copy = temporary_directory / record.name
    mask_copy = temporary_directory / mask.name
    manifest_path = temporary_directory / "revision.json"
    try:
        for path, content in ((record_copy, record_bytes), (mask_copy, mask_bytes)):
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
        manifest = {
            "version": 1,
            "revision_id": revision_id,
            "record_name": record.name,
            "record_file": record.name,
            "mask_file": mask.name,
            "record_sha256": _digest(record_bytes),
            "mask_sha256": _digest(mask_bytes),
            "created_at": created_at.isoformat(),
            "status": "complete",
        }
        descriptor = os.open(manifest_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(manifest, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        _read_valid_revision(temporary_directory.rename(final_directory), record.name)
    except (OSError, TypeError, ValueError) as exc:
        shutil.rmtree(temporary_directory, ignore_errors=True)
        shutil.rmtree(final_directory, ignore_errors=True)
        raise BackupError("Não foi possível criar uma cópia de segurança íntegra.") from exc

    created = _read_valid_revision(final_directory, record.name)
    backups = sorted(
        list_valid_backups(record, backup_root=root),
        key=lambda backup: (backup.created_at, backup.revision_id == revision_id),
        reverse=True,
    )
    cutoff = created_at - timedelta(days=retention_days) if retention_days is not None else None
    retained_count = 1
    for previous in backups:
        if previous.revision_id == revision_id:
            continue
        expired = cutoff is not None and previous.created_at < cutoff
        if expired or retained_count >= max_backups:
            shutil.rmtree(previous.directory)
        else:
            retained_count += 1
    return created


def restore_revision_backup(
    revision_directory: str | Path,
    record_path: str | Path,
    mask_path: str | Path,
    *,
    auth_service: AuthService,
    session: AuthenticatedSession,
    audit: AuditService | None = None,
) -> None:
    """Restaura uma revisão verificada através de transação JSON/PNG coordenada."""
    auth_service.require(session, Permission.RESTORE_BACKUPS)
    record = Path(record_path)
    mask = Path(mask_path)
    revision = _read_valid_revision(Path(revision_directory), record.name)
    if revision.mask_path.name != mask.name or record.parent.resolve() != mask.parent.resolve():
        raise BackupError("A cópia não corresponde aos destinos selecionados.")
    record_bytes = revision.record_path.read_bytes()
    mask_bytes = revision.mask_path.read_bytes()
    expected = {
        record: JsonRepository.fingerprint(record),
        mask: JsonRepository.fingerprint(mask),
    }
    outbox = audit_outbox_path(record)
    outputs = {record: record_bytes, mask: mask_bytes}
    if audit is not None:
        deliver_submission_events(record, audit)
        expected[outbox] = None
        outputs[outbox] = build_submission_events(
            session.username,
            expected[record],
            _digest(record_bytes),
            ["backup_restoration"],
            audit_revision=revision.revision_id,
        )

    def authorize_restore() -> None:
        auth_service.require(session, Permission.RESTORE_BACKUPS)

    def check_restore() -> None:
        authorize_restore()
        if audit_outbox_path(record).exists():
            raise BackupError("A revisão tem eventos de auditoria por recuperar.")

    try:
        commit_files(
            transaction_journal_path(record),
            outputs,
            expected_fingerprints=expected,
            pre_commit_check=check_restore,
            post_commit_check=authorize_restore,
        )
    except FileTransactionCommittedError:
        raise
    except (OSError, ValueError) as exc:
        raise BackupError("Não foi possível restaurar a revisão de forma coordenada.") from exc
    if audit is not None:
        try:
            deliver_submission_events(record, audit)
        except (OSError, ValueError) as error:
            raise FileTransactionCommittedError(
                "O restauro foi confirmado. A publicação do evento será retomada na recuperação."
            ) from error
