import errno
import io
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from security.auth_service import AuthorizationError, AuthService, Role
from services.audit_outbox import deliver_submission_events
from services.audit_service import AuditIntegrityError, AuditService
from services.clinical_submission import commit_clinical_revision
from services.json_repository import JsonRepository
from services.transaction_service import FileTransactionError, audit_outbox_path


@pytest.fixture
def submission(tmp_path):
    auth = AuthService(tmp_path / "accounts.json")
    password = "Palavra-passe sintética 123!"
    auth.provision_initial_administrator("administracao", password)
    session = auth.authenticate("administracao", password)
    with io.BytesIO() as buffer:
        Image.fromarray(np.zeros((480, 640, 3), dtype=np.uint8)).save(buffer, format="PNG")
        mask_content = buffer.getvalue()
    return {
        "auth": auth,
        "session": session,
        "audit": AuditService(tmp_path / "audit.jsonl"),
        "record": tmp_path / "ferida.json",
        "mask": tmp_path / "ferida_mixed_roi.png",
        "record_content": b'{"comentario":"Registo sintetico"}',
        "mask_content": mask_content,
        "previous_revision": None,
        "operations": ["clinical_record_created", "clinical_record_submitted"],
        "photo": None,
        "registry": None,
    }


def test_submission_audit_recovers_after_partial_delivery(submission, monkeypatch):
    audit = submission["audit"]
    record = submission["record"]
    revision, warning = commit_clinical_revision(**submission)
    assert warning is None
    assert JsonRepository.fingerprint(record) == revision
    original = audit.record_event

    def interrupt(**event):
        if event["operation"] == "clinical_record_submitted":
            raise AuditIntegrityError("Falha simulada depois do primeiro evento.")
        return original(**event)

    monkeypatch.setattr(audit, "record_event", interrupt)
    with pytest.raises(AuditIntegrityError):
        deliver_submission_events(record, audit)
    assert audit_outbox_path(record).is_file()
    assert audit.verify() == 1
    restarted = AuditService(audit.path)
    deliver_submission_events(record, restarted)
    deliver_submission_events(record, restarted)
    assert restarted.verify() == 2
    assert not audit_outbox_path(record).exists()
    assert Path(submission["mask"]).read_bytes() == submission["mask_content"]


@pytest.mark.parametrize("role", ["expired", Role.REVIEWER])
def test_clinical_backend_rejects_unauthorised_session(submission, role):
    auth = submission["auth"]
    if role == "expired":
        auth.logout(submission["session"])
    else:
        password = "Palavra-passe sintética do revisor 123!"
        auth.create_user(submission["session"], "revisor", password, role)
        submission["session"] = auth.authenticate("revisor", password)
    with pytest.raises(AuthorizationError):
        commit_clinical_revision(**submission)
    assert not submission["record"].exists()
    assert not submission["mask"].exists()
    assert not audit_outbox_path(submission["record"]).exists()


@pytest.mark.parametrize("failure", [errno.ENOSPC, errno.EACCES])
def test_staging_failure_preserves_previous_revision(submission, monkeypatch, failure):
    record = submission["record"]
    mask = submission["mask"]
    audit = submission["audit"]
    revision, _ = commit_clinical_revision(**submission)
    deliver_submission_events(record, audit)
    previous_record, previous_mask = record.read_bytes(), mask.read_bytes()
    submission.update(previous_revision=revision, record_content=b'{"idade": 54}')
    original_open = os.open

    def failed_stage(path, flags, *args, **kwargs):
        if str(path).endswith(".stage") and str(path).find(mask.name) >= 0:
            raise OSError(failure, "Falha de armazenamento simulada.")
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", failed_stage)
    with pytest.raises(FileTransactionError) as error:
        commit_clinical_revision(**submission)
    assert error.value.__cause__.errno == failure
    assert record.read_bytes() == previous_record
    assert mask.read_bytes() == previous_mask
    assert not audit_outbox_path(record).exists()
    assert audit.verify() == 2


def test_legacy_record_without_mask_retains_schema_and_audit(submission):
    record, audit = submission["record"], submission["audit"]
    repository = JsonRepository()
    repository.save(record, {"idade": "42", "campo_legado": {"valor": 1}})
    submission.update(
        previous_revision=repository.fingerprint(record),
        record_content=repository.serialize_updates(record, {"idade": "43"}),
        mask=None,
        mask_content=None,
    )
    revision, _ = commit_clinical_revision(**submission)
    deliver_submission_events(record, audit)
    assert repository.fingerprint(record) == revision
    assert repository.load(record) == {"idade": "43", "campo_legado": {"valor": 1}}
    assert repository.recover_from_backup(record)["idade"] == "42"
    assert audit.verify() == 2


def test_damaged_outbox_remains_available_for_administrative_recovery(submission):
    record, audit = submission["record"], submission["audit"]
    commit_clinical_revision(**submission)
    outbox = audit_outbox_path(record)
    damaged = b'{"version":1,"events":[]}'
    outbox.write_bytes(damaged)
    with pytest.raises(AuditIntegrityError, match="eventos pendentes"):
        deliver_submission_events(record, audit)
    assert outbox.read_bytes() == damaged
    assert audit.verify() == 0
    assert record.read_bytes() == submission["record_content"]
