import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ComentarioEspecialista import MainWindow
from core.application_state import ApplicationState
from security.auth_service import AuthorizationError, AuthService, Permission
from services.audit_service import AuditIntegrityError, AuditService
from services.image_service import ImageIdentityConflictError, ImageRecordRegistry
from services.json_repository import JsonRepository, JsonRepositoryError


class ClinicalAuditIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.window = MainWindow.__new__(MainWindow)
        self.window.path = str(self.directory)
        self.window.filename = "photo"
        self.window.window = Mock()
        self.window.application_state = ApplicationState()
        self.window.latest_photo_name = ""
        self.window._active_record_path = None
        self.window._record_version = None
        self.window.json_repository = JsonRepository()
        self.window.audit_service = AuditService(self.directory / "audit.jsonl")
        self.window.auth_service = AuthService(self.directory / "accounts.json")
        password = "Palavra-passe sintética 123!"
        self.window.auth_service.provision_initial_administrator("specialist-1", password)
        self.window.auth_session = self.window.auth_service.authenticate("specialist-1", password)

    def tearDown(self):
        self.temporary.cleanup()

    def test_record_creation_and_annotation_changes_are_audited(self):
        self.window._guardar_em_json(
            {"comentario": "Initial review", "idade": 42},
            {"ferida_roi": [[1, 2, 3, 4]]},
        )
        self.window._guardar_em_json(
            {"comentario": "Updated review", "idade": 43},
            {"ferida_roi": []},
        )

        with (self.directory / "audit.jsonl").open(encoding="utf-8") as audit_file:
            events = [json.loads(line) for line in audit_file]
        operations = [event["operation"] for event in events]
        self.assertIn("clinical_record_created", operations)
        self.assertIn("clinical_fields_modified", operations)
        self.assertIn("specialist_comment_modified", operations)
        self.assertIn("annotation_created:ferida_roi", operations)
        self.assertIn("annotation_deleted:ferida_roi", operations)
        self.assertEqual(operations.count("clinical_record_submitted"), 2)
        self.assertTrue(all(event["record_id"] == "photo" for event in events))
        self.assertEqual(self.window.audit_service.verify(), len(events))

    @patch("ComentarioEspecialista.messagebox.showerror")
    def test_post_commit_audit_failure_does_not_report_persistence_failure(self, show_error):
        record_path = self.directory / "photo"
        original_record_event = self.window.audit_service.record_event

        def fail_successful_event(**event):
            if event["result"] == "success":
                raise AuditIntegrityError("audit storage failed")
            return original_record_event(**event)

        self.window.audit_service.record_event = fail_successful_event

        self.window._guardar_em_json(
            {"comentario": "", "idade": 42},
            {"ferida_roi": []},
        )

        self.assertTrue(record_path.is_file())
        self.assertEqual(self.window.json_repository.load(record_path)["idade"], 42)
        show_error.assert_called_once()
        self.assertIn("guardados", show_error.call_args.args[0].lower())
        self.assertEqual(self.window.audit_service.verify(), 1)

    @patch("ComentarioEspecialista.messagebox.showwarning")
    def test_denied_permission_is_written_to_audit(self, _warning):
        self.window.window = Mock()
        self.window.auth_service = Mock()
        self.window.auth_session = SimpleNamespace(username="specialist-1")
        self.window.auth_service.require.side_effect = AuthorizationError("denied")

        self.assertFalse(self.window._require_permission(Permission.EDIT_ANNOTATIONS))

        with (self.directory / "audit.jsonl").open(encoding="utf-8") as audit_file:
            event = json.loads(audit_file.readline())
        self.assertEqual(event["operation"], "authorization_denied:edit_annotations")
        self.assertEqual(event["result"], "failure")

    def test_image_reassociation_logs_started_and_successful_events(self):
        self.window.auth_service = Mock()
        self.window.auth_session = SimpleNamespace(username="specialist-1")
        registry = Mock(spec=ImageRecordRegistry)
        expected_paths = Mock()
        registry.reassociate_photo.return_value = expected_paths

        paths, audit_warning = self.window._reassociate_with_audit(
            registry,
            "photo.png",
            action="existing_record",
            record_id="case.json",
        )

        self.assertIs(paths, expected_paths)
        self.assertIsNone(audit_warning)
        registry.reassociate_photo.assert_called_once_with(
            "photo.png",
            action="existing_record",
            confirmed=True,
            auth_service=self.window.auth_service,
            session=self.window.auth_session,
        )
        with (self.directory / "audit.jsonl").open(encoding="utf-8") as audit_file:
            events = [json.loads(line) for line in audit_file]
        self.assertEqual(
            [event["result"] for event in events],
            ["started", "success"],
        )
        self.assertTrue(
            all(event["operation"] == "image_reassociation_existing_record" for event in events)
        )

    def test_failed_image_reassociation_is_audited(self):
        self.window.auth_service = Mock()
        self.window.auth_session = SimpleNamespace(username="specialist-1")
        registry = Mock(spec=ImageRecordRegistry)
        registry.reassociate_photo.side_effect = ImageIdentityConflictError("changed")

        with self.assertRaises(ImageIdentityConflictError):
            self.window._reassociate_with_audit(
                registry,
                "photo.png",
                action="new_record",
                record_id="case.json",
            )

        with (self.directory / "audit.jsonl").open(encoding="utf-8") as audit_file:
            events = [json.loads(line) for line in audit_file]
        self.assertEqual(
            [event["result"] for event in events],
            ["started", "failure"],
        )

    @patch("ComentarioEspecialista.messagebox.showerror")
    @patch("ComentarioEspecialista.recover_transaction")
    def test_recovery_success_is_not_reported_as_failure_when_audit_write_fails(
        self,
        recover,
        show_error,
    ):
        journal = self.directory / "case.json.biovision-txn.json"
        journal.touch()
        self.window.window = Mock()
        self.window._record_audit_event = Mock(
            side_effect=AuditIntegrityError("audit is read-only")
        )

        recovered = self.window._recover_pending_transactions()

        self.assertFalse(recovered)
        recover.assert_called_once_with(journal)
        self.assertIn("Recuperação concluída", show_error.call_args.args[0])

    @patch("ComentarioEspecialista.messagebox.showerror")
    @patch(
        "ComentarioEspecialista.recover_transaction",
        side_effect=OSError("journal invalid"),
    )
    def test_recovery_failure_is_reported_as_failure(self, _recover, show_error):
        journal = self.directory / "case.json.biovision-txn.json"
        journal.touch()
        self.window.window = Mock()
        self.window._record_audit_event = Mock()

        recovered = self.window._recover_pending_transactions()

        self.assertFalse(recovered)
        self.window._record_audit_event.assert_called_once()
        self.assertEqual(
            self.window._record_audit_event.call_args.args[0],
            "transaction_recovery",
        )
        self.assertEqual(
            self.window._record_audit_event.call_args.kwargs["result"],
            "failure",
        )
        self.assertIn("Recuperação necessária", show_error.call_args.args[0])

    @patch("ComentarioEspecialista.messagebox.showinfo")
    @patch("ComentarioEspecialista.messagebox.askyesno", return_value=True)
    def test_corrupt_json_backup_restore_requires_permission_and_is_audited(
        self,
        _confirm,
        _show_info,
    ):
        record_path = self.directory / "photo.json"
        record_path.write_text("{", encoding="utf-8")
        record_path.with_suffix(".json.bak").write_text("{}", encoding="utf-8")
        self.window.window = Mock()
        self.window._require_permission = Mock(return_value=True)
        self.window.json_repository.load = Mock(side_effect=JsonRepositoryError("invalid JSON"))
        self.window.json_repository.restore_from_backup = Mock(return_value={"comentario": ""})
        self.window._record_audit_event = Mock()

        recovered = self.window.load_record_with_recovery(str(record_path))

        self.assertEqual(recovered, {"comentario": ""})
        self.window._require_permission.assert_called_once()
        self.assertEqual(
            self.window._require_permission.call_args.args[0],
            Permission.RESTORE_BACKUPS,
        )
        self.window.json_repository.restore_from_backup.assert_called_once_with(str(record_path))
        self.assertEqual(
            [call.args[0] for call in self.window._record_audit_event.call_args_list],
            ["backup_restoration", "backup_restoration"],
        )
        self.assertEqual(
            [call.kwargs["result"] for call in self.window._record_audit_event.call_args_list],
            ["started", "success"],
        )

    @patch("ComentarioEspecialista.messagebox.askyesno", return_value=True)
    def test_corrupt_json_backup_restore_stops_when_unauthorized(self, _confirm):
        record_path = self.directory / "photo.json"
        record_path.write_text("{", encoding="utf-8")
        record_path.with_suffix(".json.bak").write_text("{}", encoding="utf-8")
        self.window.window = Mock()
        self.window._require_permission = Mock(return_value=False)
        self.window.json_repository.load = Mock(side_effect=JsonRepositoryError("invalid JSON"))
        self.window.json_repository.restore_from_backup = Mock()

        self.assertIsNone(self.window.load_record_with_recovery(str(record_path)))
        self.window.json_repository.restore_from_backup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
