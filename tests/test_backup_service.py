import io
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from security.auth_service import AuthorizationError, AuthService, Role
from services.audit_outbox import deliver_submission_events
from services.audit_service import AuditService
from services.backup_service import (
    BackupError,
    create_revision_backup,
    list_valid_backups,
    restore_revision_backup,
)
from services.transaction_service import FileTransactionCommittedError, audit_outbox_path


def _mask_bytes(color):
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), color).save(buffer, format="PNG")
    return buffer.getvalue()


class RevisionBackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name)
        self.record = self.folder / "photo.json"
        self.mask = self.folder / "photo_mixed_roi.png"
        self.backup_root = self.folder / "backups"
        self.auth = AuthService(self.folder / "security" / "accounts.json")
        self.auth.provision_initial_administrator("admin", "a-very-long-password")
        self.session = self.auth.authenticate("admin", "a-very-long-password")
        self.record.write_text('{"revision": 1}', encoding="utf-8")
        self.mask.write_bytes(_mask_bytes((255, 0, 0)))

    def tearDown(self):
        self.temporary.cleanup()

    def test_backup_contains_verified_json_mask_pair_and_hashes(self):
        backup = create_revision_backup(
            self.record,
            self.mask,
            backup_root=self.backup_root,
        )

        self.assertEqual(len(list_valid_backups(self.record, backup_root=self.backup_root)), 1)
        self.assertEqual(json.loads(backup.record_path.read_text())["revision"], 1)
        self.assertEqual(backup.mask_path.read_bytes(), self.mask.read_bytes())
        self.assertTrue((backup.directory / "revision.json").is_file())

    @unittest.skipIf(os.name == "nt", "O modo POSIX requer um sistema POSIX.")
    def test_backup_restricts_directory_and_exported_files(self):
        backup = create_revision_backup(self.record, self.mask, backup_root=self.backup_root)
        self.assertEqual(stat.S_IMODE(backup.directory.stat().st_mode), 0o700)
        for path in (backup.record_path, backup.mask_path, backup.directory / "revision.json"):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_restore_replaces_json_and_mask_as_a_single_transaction(self):
        backup = create_revision_backup(
            self.record,
            self.mask,
            backup_root=self.backup_root,
        )
        self.record.write_text('{"revision": 2}', encoding="utf-8")
        self.mask.write_bytes(_mask_bytes((0, 255, 0)))

        restore_revision_backup(
            backup.directory,
            self.record,
            self.mask,
            auth_service=self.auth,
            session=self.session,
        )

        self.assertEqual(json.loads(self.record.read_text())["revision"], 1)
        self.assertEqual(self.mask.read_bytes(), _mask_bytes((255, 0, 0)))

    def test_corrupted_backup_is_rejected_and_never_restored(self):
        backup = create_revision_backup(
            self.record,
            self.mask,
            backup_root=self.backup_root,
        )
        backup.mask_path.write_bytes(b"corrupted")

        with self.assertRaises(BackupError):
            list_valid_backups(self.record, backup_root=self.backup_root)
        with self.assertRaises(BackupError):
            restore_revision_backup(
                backup.directory,
                self.record,
                self.mask,
                auth_service=self.auth,
                session=self.session,
            )
        self.assertEqual(json.loads(self.record.read_text())["revision"], 1)

    def test_committed_restore_replays_its_audit_event_after_restart(self):
        backup = create_revision_backup(self.record, self.mask, backup_root=self.backup_root)
        self.record.write_text('{"revision": 2}', encoding="utf-8")
        self.mask.write_bytes(_mask_bytes((0, 255, 0)))
        audit = AuditService(self.folder / "ledger.jsonl")
        with patch.object(audit, "record_event", side_effect=OSError("Escrita interrompida")):
            with self.assertRaises(FileTransactionCommittedError):
                restore_revision_backup(
                    backup.directory,
                    self.record,
                    self.mask,
                    auth_service=self.auth,
                    session=self.session,
                    audit=audit,
                )
        self.assertEqual(self.record.read_bytes(), backup.record_path.read_bytes())
        self.assertEqual(self.mask.read_bytes(), backup.mask_path.read_bytes())
        self.assertTrue(audit_outbox_path(self.record).is_file())
        restarted = AuditService(audit.path)
        deliver_submission_events(self.record, restarted)
        deliver_submission_events(self.record, restarted)
        self.assertEqual(restarted.verify(), 1)
        event = json.loads(audit.path.read_text(encoding="utf-8"))
        self.assertEqual(event["operation"], "backup_restoration")
        self.assertEqual(event["new_revision_id"], backup.revision_id)

    def test_backup_restore_requires_administrator_authorization(self):
        backup = create_revision_backup(
            self.record,
            self.mask,
            backup_root=self.backup_root,
        )
        self.auth.create_user(
            self.session,
            "reviewer",
            "reviewer-long-password",
            Role.REVIEWER,
        )
        reviewer = self.auth.authenticate("reviewer", "reviewer-long-password")
        self.record.write_text('{"revision": 2}', encoding="utf-8")
        original_mask = _mask_bytes((0, 255, 0))
        self.mask.write_bytes(original_mask)

        with self.assertRaises(AuthorizationError):
            restore_revision_backup(
                backup.directory,
                self.record,
                self.mask,
                auth_service=self.auth,
                session=reviewer,
            )

        self.assertEqual(json.loads(self.record.read_text())["revision"], 2)
        self.assertEqual(self.mask.read_bytes(), original_mask)

    def test_backup_manifest_rejects_paths_outside_revision_directory(self):
        backup = create_revision_backup(
            self.record,
            self.mask,
            backup_root=self.backup_root,
        )
        manifest_path = backup.directory / "revision.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["record_file"] = "../photo.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        with self.assertRaises(BackupError):
            list_valid_backups(self.record, backup_root=self.backup_root)

    def test_retention_keeps_newest_valid_backup_and_respects_count(self):
        first = datetime(2026, 1, 1, tzinfo=timezone.utc)
        revisions = []
        for day in range(3):
            self.record.write_text(json.dumps({"revision": day}), encoding="utf-8")
            revisions.append(
                create_revision_backup(
                    self.record,
                    self.mask,
                    backup_root=self.backup_root,
                    max_backups=2,
                    retention_days=None,
                    now=first,
                )
            )

        remaining = list_valid_backups(self.record, backup_root=self.backup_root)

        self.assertEqual(len(remaining), 2)
        self.assertIn(revisions[2].revision_id, {backup.revision_id for backup in remaining})

    def test_incomplete_json_mask_pair_is_rejected(self):
        self.mask.unlink()

        with self.assertRaises(BackupError):
            create_revision_backup(
                self.record,
                self.mask,
                backup_root=self.backup_root,
            )

    def test_retention_limits_and_timezone_are_validated(self):
        for options in (
            {"max_backups": 0},
            {"retention_days": -1},
            {"now": datetime(2026, 1, 1)},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                create_revision_backup(
                    self.record,
                    self.mask,
                    backup_root=self.backup_root,
                    **options,
                )


if __name__ == "__main__":
    unittest.main()
