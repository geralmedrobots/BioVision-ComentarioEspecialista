import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from security.auth_service import Permission
from services.backup_service import BackupError, RevisionBackup
from views.backup_view import BackupManagerDialog


class BackupManagerDialogTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name)
        self.record = self.folder / "photo.json"
        self.mask = self.folder / "photo_mixed_roi.png"
        self.record.write_text('{"revision": 2}', encoding="utf-8")
        self.mask.write_bytes(b"mask")
        self.revision = RevisionBackup(
            revision_id="revision-1",
            directory=self.folder / "revision-1",
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            record_path=self.folder / "revision-1" / self.record.name,
            mask_path=self.folder / "revision-1" / self.mask.name,
        )
        self.dialog = BackupManagerDialog.__new__(BackupManagerDialog)
        self.dialog.record_path = self.record
        self.dialog.mask_path = self.mask
        self.dialog.auth_service = Mock()
        self.dialog.session = SimpleNamespace(username="specialist-1")
        self.dialog.audit_service = Mock()
        self.dialog.backups = [self.revision]
        self.dialog.on_restored = Mock()
        self.dialog.window = Mock()
        self.dialog.table = Mock()
        self.dialog.table.get_children.return_value = ()

    def tearDown(self):
        self.temporary.cleanup()

    @patch("views.backup_view.messagebox.showinfo")
    @patch("views.backup_view.messagebox.askyesno", return_value=True)
    @patch("views.backup_view.restore_revision_backup")
    @patch("views.backup_view.create_revision_backup")
    def test_restore_saves_current_pair_then_restores_and_refreshes_parent(
        self,
        create_backup,
        restore,
        _confirm,
        _info,
    ):
        self.dialog.table.selection.return_value = ("revision-1",)

        self.dialog.restore_selected()

        create_backup.assert_called_once_with(
            self.record, self.mask, authorization=(self.dialog.auth_service, self.dialog.session)
        )
        restore.assert_called_once_with(
            self.revision.directory,
            self.record,
            self.mask,
            auth_service=self.dialog.auth_service,
            session=self.dialog.session,
            audit=self.dialog.audit_service,
        )
        self.dialog.auth_service.require.assert_any_call(
            self.dialog.session,
            Permission.CREATE_BACKUPS,
        )
        self.dialog.window.destroy.assert_called_once()
        self.dialog.on_restored.assert_called_once()

    @patch("views.backup_view.messagebox.askyesno", return_value=False)
    @patch("views.backup_view.restore_revision_backup")
    def test_cancelled_confirmation_does_not_restore(self, restore, _confirm):
        self.dialog.table.selection.return_value = ("revision-1",)

        self.dialog.restore_selected()

        restore.assert_not_called()
        self.dialog.on_restored.assert_not_called()

    @patch("views.backup_view.messagebox.showerror")
    @patch("views.backup_view.messagebox.askyesno", return_value=True)
    @patch("views.backup_view.restore_revision_backup", side_effect=BackupError("failed"))
    @patch("views.backup_view.create_revision_backup")
    @patch("views.backup_view.list_valid_backups", return_value=[])
    def test_restore_error_is_reported_and_list_is_refreshed(
        self,
        _list_backups,
        _create_backup,
        _restore,
        _confirm,
        show_error,
    ):
        self.dialog.table.selection.return_value = ("revision-1",)

        self.dialog.restore_selected()

        show_error.assert_called_once()
        self.dialog.window.destroy.assert_not_called()
        self.dialog.on_restored.assert_not_called()
        self.dialog.table.delete.assert_called_once_with()

    @patch("views.backup_view.messagebox.showwarning")
    def test_restore_without_selection_prompts_user(self, warning):
        self.dialog.table.selection.return_value = ()

        self.dialog.restore_selected()

        warning.assert_called_once()

    @patch("views.backup_view.messagebox.showerror")
    @patch("views.backup_view.list_valid_backups", side_effect=BackupError("damaged"))
    def test_refresh_reports_invalid_backup_store(self, _list_backups, show_error):
        self.dialog.table.delete.return_value = None

        self.dialog.refresh()

        self.assertEqual(self.dialog.backups, [])
        show_error.assert_called_once()

    @patch("views.backup_view.messagebox.showerror")
    def test_create_backup_requires_authorized_session(self, show_error):
        from security.auth_service import AuthorizationError

        self.dialog.auth_service.require.side_effect = AuthorizationError("expired")

        self.dialog.create_backup()

        show_error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
