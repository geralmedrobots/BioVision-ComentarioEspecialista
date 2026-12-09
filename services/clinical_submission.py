"""Fronteira de autorização para confirmar uma revisão clínica."""

from __future__ import annotations

import hashlib
from functools import partial
from pathlib import Path

from security.auth_service import AuthenticatedSession, AuthService, Permission
from services.audit_outbox import build_submission_events, deliver_submission_events
from services.audit_service import AuditService
from services.backup_service import BackupError, create_revision_backup
from services.image_service import ImageRecordRegistry, PhotoPaths
from services.json_repository import JsonRepository, RecordConflictError
from services.transaction_service import (
    FileTransactionCommittedError,
    audit_outbox_path,
    commit_files,
    transaction_journal_path,
)


def commit_clinical_revision(
    *,
    auth: AuthService,
    session: AuthenticatedSession,
    audit: AuditService,
    record: Path,
    mask: Path | None,
    record_content: bytes,
    mask_content: bytes | None,
    previous_revision: str | None,
    operations: list[str],
    photo: PhotoPaths | None,
    registry: ImageRecordRegistry | None,
) -> tuple[str, str | None]:
    """Grava o par clínico e os eventos com o mesmo journal de recuperação."""

    def authorize() -> None:
        auth.require(session, Permission.EDIT_ANNOTATIONS)
        auth.require(session, Permission.SUBMIT_RECORDS)
        if previous_revision is None:
            auth.require(session, Permission.CREATE_RECORDS)

    authorize()
    if (mask is None) != (mask_content is None):
        raise ValueError("A saída de máscara tem de incluir o caminho e o conteúdo.")
    if not record.name.lower().endswith(".json"):
        raise ValueError("O registo clínico tem de usar a extensão JSON.")
    if photo is not None and (photo.record != record or photo.mask != mask):
        raise ValueError("A revisão não corresponde à fotografia selecionada.")
    deliver_submission_events(record, audit)
    if JsonRepository.fingerprint(record) != previous_revision:
        raise RecordConflictError("O registo foi alterado desde que foi aberto.")
    mask_revision = JsonRepository.fingerprint(mask) if mask is not None else None
    if mask_revision is not None:
        if previous_revision is None:
            raise BackupError("Existe uma máscara sem registo JSON associado.")
        if mask is not None:
            create_revision_backup(record, mask, authorization=(auth, session))

    revision = hashlib.sha256(record_content).hexdigest()
    outbox = audit_outbox_path(record)
    outputs = {
        record: record_content,
        outbox: build_submission_events(session.username, previous_revision, revision, operations),
    }
    expected = {record: previous_revision, outbox: None}
    if mask is not None and mask_content is not None:
        outputs[mask] = mask_content
        expected[mask] = mask_revision
    if previous_revision is not None:
        outputs[record.with_name(record.name + ".bak")] = record.read_bytes()
    verify_photo = partial(registry.verify_photo, photo) if registry and photo else None
    lock_paths = (photo.image,) if verify_photo is not None and photo is not None else ()

    def final_check() -> None:
        authorize()
        if verify_photo is not None:
            verify_photo()

    try:
        commit_files(
            transaction_journal_path(record),
            outputs,
            expected_fingerprints=expected,
            lock_paths=lock_paths,
            pre_commit_check=final_check,
            post_commit_check=final_check,
        )
    except FileTransactionCommittedError as warning:
        return revision, str(warning)
    return revision, None
