import json
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from services.audit_service import AuditIntegrityError, AuditService


class AuditServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / "clinical-audit.jsonl"
        self.audit = AuditService(self.path)

    def tearDown(self):
        self.temporary.cleanup()

    def test_append_records_required_metadata_and_verifies_hash_chain(self):
        first = self.audit.record_event(
            specialist_id="specialist-1",
            record_id="case-1.json",
            operation="clinical_record_created",
            previous_revision_id=None,
            new_revision_id="revision-1",
            result="success",
        )
        second = self.audit.record_event(
            specialist_id="specialist-1",
            record_id="case-1.json",
            operation="annotation_modified",
            previous_revision_id="revision-1",
            new_revision_id="revision-2",
            result="success",
        )

        self.assertEqual(self.audit.verify(), 2)
        self.assertEqual(second["previous_hash"], first["event_hash"])
        stored = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual(stored[0]["specialist_id"], "specialist-1")
        self.assertEqual(stored[0]["record_id"], "case-1.json")
        self.assertNotIn("comment", stored[0])

    def test_modified_event_is_detected(self):
        self.audit.record_event(
            specialist_id="specialist-1",
            record_id="case-1.json",
            operation="clinical_record_submitted",
            previous_revision_id=None,
            new_revision_id="revision-1",
            result="success",
        )
        value = json.loads(self.path.read_text(encoding="utf-8"))
        value["operation"] = "record_deleted"
        self.path.write_text(json.dumps(value) + "\n", encoding="utf-8")

        with self.assertRaises(AuditIntegrityError):
            self.audit.verify()

    def test_partial_or_malformed_event_fails_closed(self):
        self.path.write_text('{"event_id":"incomplete"}\n', encoding="utf-8")

        with self.assertRaises(AuditIntegrityError):
            self.audit.record_event(
                specialist_id="specialist-1",
                record_id="case-1.json",
                operation="clinical_record_submitted",
                previous_revision_id=None,
                new_revision_id="revision-1",
                result="success",
            )

    def test_required_identifiers_are_validated(self):
        with self.assertRaises(ValueError):
            self.audit.record_event(
                specialist_id="",
                record_id="case-1.json",
                operation="clinical_record_submitted",
                previous_revision_id=None,
                new_revision_id=None,
                result="success",
            )

    def test_checkpoint_detects_tail_removal_after_restart(self):
        self._append()
        valid_prefix = self.path.read_bytes()
        self._append()
        self.path.write_bytes(valid_prefix)
        with self.assertRaises(AuditIntegrityError):
            AuditService(self.path).verify()

    def test_checkpoint_detects_deleted_ledger_before_append(self):
        self._append()
        self.path.unlink()
        with self.assertRaises(AuditIntegrityError):
            self._append(AuditService(self.path))
        self.assertFalse(self.path.exists())

    def test_interrupted_append_without_newline_is_rejected(self):
        self._append()
        with self.path.open("ab") as file:
            file.write(b'{"event_id":"incompleto"')
        with self.assertRaisesRegex(AuditIntegrityError, "último evento"):
            AuditService(self.path).verify()

    def test_malformed_checkpoint_blocks_verification(self):
        self._append()
        checkpoint = self.path.with_name(self.path.name + ".head")
        for invalid in ("[]", "{", '{"count": true, "head": "inválido"}'):
            with self.subTest(checkpoint=invalid):
                checkpoint.write_text(invalid, encoding="utf-8")
                with self.assertRaisesRegex(AuditIntegrityError, "ponto de controlo"):
                    AuditService(self.path).verify()

    def test_concurrent_instances_preserve_order_and_unique_events(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self._append(AuditService(self.path)), range(12)))
        self.assertEqual(len({event["event_id"] for event in results}), 12)
        self.assertEqual(self.audit.verify(), 12)

    def _append(self, audit=None):
        return (audit or self.audit).record_event(
            specialist_id="specialist-1",
            record_id="case-1.json",
            operation="clinical_record_submitted",
            previous_revision_id=None,
            new_revision_id="revision-1",
            result="success",
        )

    @unittest.skipIf(os.name == "nt", "POSIX file modes are not available on Windows")
    def test_audit_permissions_do_not_change_parent_directory_permissions(self):
        parent_mode = 0o755
        self.path.parent.chmod(parent_mode)

        self.audit.record_event(
            specialist_id="specialist-1",
            record_id="case-1.json",
            operation="clinical_record_created",
            previous_revision_id=None,
            new_revision_id="revision-1",
            result="success",
        )

        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), parent_mode)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("specialist_id", ""),
        ("record_id", None),
        ("operation", ""),
        ("previous_revision_id", 9),
        ("new_revision_id", False),
        ("timestamp", "2026-12-04T10:00:00"),
        ("result", "desconhecido"),
        ("event_id", "não é um UUID"),
    ],
)
def test_invalid_audit_metadata_is_rejected_even_with_matching_hash(tmp_path, field, value):
    audit = AuditService(tmp_path / "synthetic.jsonl")
    event = audit.record_event(
        specialist_id="especialista-sintetico",
        record_id="case-1.json",
        operation="clinical_record_submitted",
        previous_revision_id=None,
        new_revision_id="revision-1",
        result="success",
    )
    payload = dict(event)
    payload.pop("event_hash")
    payload[field] = value
    payload["event_hash"] = audit._event_hash(payload)
    audit.path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    with pytest.raises(AuditIntegrityError):
        AuditService(audit.path).verify()


def test_retry_rejects_reuse_of_an_event_id_for_a_different_revision(tmp_path):
    audit = AuditService(tmp_path / "synthetic.jsonl")
    values = {
        "specialist_id": "especialista-sintetico",
        "record_id": "case-1.json",
        "operation": "clinical_record_submitted",
        "previous_revision_id": None,
        "new_revision_id": "revision-1",
        "result": "success",
    }
    event = audit.record_event(**values)
    with pytest.raises(AuditIntegrityError, match="associado a outro evento"):
        audit.record_event(
            **{**values, "new_revision_id": "revision-2"}, event_id=event["event_id"]
        )
    assert audit.verify() == 1


def test_audit_append_permission_error_preserves_verified_history(tmp_path, monkeypatch):
    audit = AuditService(tmp_path / "synthetic.jsonl")
    values = {
        "specialist_id": "especialista-sintetico",
        "record_id": "case-1.json",
        "operation": "clinical_record_submitted",
        "previous_revision_id": None,
        "new_revision_id": "revision-1",
        "result": "success",
    }
    audit.record_event(**values)
    previous = audit.path.read_bytes()
    original_open = os.open

    def deny_audit_write(path, flags, *args, **kwargs):
        if Path(path) == audit.path:
            raise PermissionError("Falha sintética de permissões.")
        return original_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(os, "open", deny_audit_write)
        with pytest.raises(AuditIntegrityError, match="guardar o evento"):
            audit.record_event(**values)
    assert audit.path.read_bytes() == previous
    assert audit.verify() == 1


if __name__ == "__main__":
    unittest.main()
