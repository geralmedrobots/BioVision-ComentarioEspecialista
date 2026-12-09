import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from security.auth_service import AuthenticationError, Role
from services.audit_service import AuditIntegrityError, AuditService
from views.account_view import AccountManagerDialog
from views.login_view import LoginDialog


class LoginAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.audit = AuditService(Path(self.temporary.name) / "auth-audit.jsonl")
        self.dialog = LoginDialog.__new__(LoginDialog)
        self.dialog.audit_service = self.audit
        self.dialog.window = Mock()
        self.dialog.username = Mock()
        self.dialog.username.get.return_value = "specialist-1"
        self.dialog.password = Mock()
        self.dialog.password.get.return_value = "invalid-password"
        self.dialog.confirm_password = None
        self.dialog.auth_service = Mock()

    def tearDown(self):
        self.temporary.cleanup()

    @patch("views.login_view.messagebox.showwarning")
    def test_failed_authentication_is_audited_without_password(self, _warning):
        self.dialog.auth_service.authenticate.side_effect = AuthenticationError("invalid")

        self.dialog.authenticate()

        event = json.loads(self.audit.path.read_text(encoding="utf-8"))
        self.assertEqual(event["specialist_id"], "specialist-1")
        self.assertEqual(event["operation"], "authentication_failed")
        self.assertEqual(event["result"], "failure")
        self.assertNotIn("invalid-password", self.audit.path.read_text(encoding="utf-8"))
        self.dialog.window.destroy.assert_not_called()

    @patch("views.login_view.messagebox.showerror")
    def test_successful_login_is_rejected_if_audit_write_fails(self, show_error):
        session = SimpleNamespace(username="specialist-1")
        self.dialog.auth_service.authenticate.return_value = session
        self.dialog.auth_service.logout = Mock()
        self.dialog.audit_service.record_event = Mock(
            side_effect=AuditIntegrityError("audit is read-only")
        )

        self.dialog.authenticate()

        self.dialog.auth_service.logout.assert_called_once_with(session)
        self.assertIsNone(self.dialog.result)
        self.dialog.window.destroy.assert_not_called()
        show_error.assert_called_once()


class AccountAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.audit = AuditService(Path(self.temporary.name) / "clinical-audit.jsonl")
        self.dialog = AccountManagerDialog.__new__(AccountManagerDialog)
        self.dialog.auth_service = Mock()
        self.dialog.session = SimpleNamespace(username="administrator")
        self.dialog.audit_service = self.audit
        self.dialog.window = Mock()
        self.dialog.new_username = Mock()
        self.dialog.new_username.get.return_value = "reviewer-1"
        self.dialog.new_password = Mock()
        self.dialog.new_password.get.return_value = "not-recorded-password"
        self.dialog.new_role = Mock()
        self.dialog.new_role.get.return_value = Role.REVIEWER.value
        self.dialog.refresh = Mock()

    def tearDown(self):
        self.temporary.cleanup()

    @patch("views.account_view.messagebox.showinfo")
    def test_user_creation_is_audited_without_credentials(self, _info):
        self.dialog.create_user()

        start, event = map(json.loads, self.audit.path.read_text(encoding="utf-8").splitlines())
        self.assertEqual(start["operation"], event["operation"])
        self.assertEqual(start["result"], "started")
        self.assertEqual(event["specialist_id"], "administrator")
        self.assertEqual(event["record_id"], "account:reviewer-1")
        self.assertEqual(event["operation"], "user_creation")
        self.assertEqual(event["result"], "success")
        self.assertNotIn("not-recorded-password", self.audit.path.read_text(encoding="utf-8"))
        self.dialog.auth_service.create_user.assert_called_once()

    @patch("views.account_view.messagebox.showerror")
    def test_audit_failure_after_user_creation_is_reported_as_applied(self, show_error):
        self.dialog.audit_service.record_event = Mock(
            side_effect=(None, AuditIntegrityError("audit unavailable"))
        )

        self.dialog.create_user()

        self.dialog.auth_service.create_user.assert_called_once()
        self.dialog.refresh.assert_called_once()
        show_error.assert_called_once()
        self.assertIn("aplicada", show_error.call_args.args[0].lower())

    @patch("views.account_view.messagebox.showerror")
    def test_account_mutation_stops_when_intent_cannot_be_audited(self, show_error):
        self.dialog.audit_service.record_event = Mock(side_effect=AuditIntegrityError("audit"))
        self.dialog.create_user()
        self.dialog.auth_service.create_user.assert_not_called()
        show_error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
