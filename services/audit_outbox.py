"""Eventos de submissão guardados juntamente com a revisão clínica."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from services.audit_service import AuditIntegrityError, AuditService
from services.json_repository import JsonRepository
from services.transaction_service import audit_outbox_path, transaction_journal_path


def build_submission_events(
    specialist_id: str,
    previous_revision: str | None,
    revision: str,
    operations: list[str],
    *,
    audit_revision: str | None = None,
) -> bytes:
    if not operations or any(not operation.strip() for operation in operations):
        raise ValueError("A revisão necessita de operações de auditoria válidas.")
    payload = {
        "version": 1,
        "specialist_id": specialist_id,
        "previous_revision": previous_revision,
        "revision": revision,
        "audit_revision": audit_revision or revision,
        "events": {str(uuid.uuid4()): operation for operation in operations},
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def deliver_submission_events(record: Path, audit: AuditService) -> None:
    """Publica uma revisão confirmada e conserva o ficheiro se falhar algum evento."""
    outbox = audit_outbox_path(record)
    if not outbox.is_file():
        return
    with JsonRepository._exclusive_lock(record), JsonRepository._exclusive_lock(outbox):
        if not outbox.is_file():
            return
        if transaction_journal_path(record).exists():
            raise AuditIntegrityError("A transação ainda necessita de recuperação.")
        try:
            data = json.loads(outbox.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("Versão inválida.")
            revision = data["revision"]
            audit_revision = data.get("audit_revision", revision)
            previous_revision = data["previous_revision"]
            specialist = data["specialist_id"]
            events = data["events"]
            if (
                not isinstance(revision, str)
                or not isinstance(audit_revision, str)
                or not audit_revision
                or JsonRepository.fingerprint(record) != revision
                or (previous_revision is not None and not isinstance(previous_revision, str))
                or not isinstance(specialist, str)
                or not isinstance(events, dict)
                or not events
            ):
                raise ValueError("O evento pendente não corresponde à revisão.")
            for event_id, operation in events.items():
                if not isinstance(operation, str):
                    raise ValueError("Operação inválida.")
                uuid.UUID(event_id)
        except (KeyError, TypeError, ValueError) as error:
            raise AuditIntegrityError("Os eventos pendentes da revisão são inválidos.") from error
        for event_id, operation in events.items():
            audit.record_event(
                specialist_id=specialist,
                record_id=record.name,
                operation=operation,
                previous_revision_id=previous_revision,
                new_revision_id=audit_revision,
                result="success",
                event_id=event_id,
            )
        outbox.unlink()
