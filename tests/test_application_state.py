import tempfile
import unittest
from pathlib import Path

from core.application_state import ApplicationState, OperationStatus
from services.image_service import resolve_photo_paths


class ApplicationStateTests(unittest.TestCase):
    def test_selecting_photo_resets_roi_and_marks_the_current_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "wound.png"
            image.write_bytes(b"synthetic-image")
            photo = resolve_photo_paths(folder, image.name)
            state = ApplicationState(active_roi_category="ferida", unsaved_changes=True)

            state.select_photo(photo, "revision-1")

            self.assertEqual(state.selected_photo_name, image.name)
            self.assertEqual(state.photo_paths, photo)
            self.assertEqual(state.active_record_path, photo.record)
            self.assertEqual(state.active_mask_path, photo.mask)
            self.assertEqual(state.record_revision, "revision-1")
            self.assertEqual(state.active_roi_category, "background")
            self.assertFalse(state.unsaved_changes)

    def test_roi_transition_rejects_unknown_categories(self):
        state = ApplicationState()

        with self.assertRaises(ValueError):
            state.set_roi_category("unknown")

    def test_transaction_state_tracks_success_and_failure(self):
        state = ApplicationState()
        state.mark_dirty()
        state.begin_transaction()

        with self.assertRaises(RuntimeError):
            state.begin_transaction()

        state.finish_transaction(success=True, revision="revision-2")
        self.assertEqual(state.transaction_status, OperationStatus.SUCCEEDED)
        self.assertEqual(state.record_revision, "revision-2")
        self.assertFalse(state.unsaved_changes)

        state.begin_transaction()
        state.finish_transaction(success=False)
        self.assertEqual(state.transaction_status, OperationStatus.FAILED)
        self.assertIn("transaction_failed", state.transition_history)


if __name__ == "__main__":
    unittest.main()
