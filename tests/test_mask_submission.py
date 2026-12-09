import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ComentarioEspecialista import MainWindow, PendingMaskSubmission
from core.application_state import ApplicationState
from services.image_service import PhotoPaths
from services.mask_worker import MaskGenerationCancelled, MaskGenerationResult


class MaskSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.window = object.__new__(MainWindow)
        self.photo = PhotoPaths(
            image=Path("photo.png"),
            record=Path("photo.json"),
            mask=Path("photo_mixed_roi.png"),
            has_stem_collision=False,
            image_id="image-1",
            content_sha256="a" * 64,
            file_identity="1:2",
        )
        self.pending = PendingMaskSubmission(
            job_id="job-1",
            clinical_data={"comentario": "review"},
            roi_data={"roi da ferida": [1, 2, 3, 4, 5, 6]},
            form_snapshot=("unchanged",),
            photo_id=self.photo.image_id,
            record_path=self.photo.record,
            revision="revision-1",
        )
        self.window.application_state = ApplicationState()
        self.window._record_version = "revision-1"
        self.window.window = object()
        self.window._pending_mask_submission = self.pending
        self.window.submeter_button = Mock()
        self.window._active_photo_paths = self.photo
        self.window._active_record_path = self.photo.record
        self.window._form_snapshot = Mock(return_value=("unchanged",))
        self.window.guardar_em_json = Mock()
        self.window._reset_form_after_submission = Mock()

    def test_completed_mask_is_submitted_only_for_unchanged_snapshot(self):
        result = MaskGenerationResult("job-1", "revision-1", b"mask-png", None)

        self.window._finish_mask_submission(result)

        self.window.guardar_em_json.assert_called_once_with(
            self.pending.clinical_data,
            self.pending.roi_data,
            mask_content=b"mask-png",
        )
        self.window._reset_form_after_submission.assert_called_once_with()
        self.assertIsNone(self.window._pending_mask_submission)

    def test_submit_captures_roi_snapshot_and_schedules_ui_poll(self):
        self.window._mask_worker = Mock()
        self.window._mask_worker.submit.return_value = "job-2"
        self.window._schedule_mask_result_poll = Mock()
        roi_data = {
            "roi tecido intacto": [],
            "roi da ferida": [1, 2, 3, 4, 5, 6],
            "roi tecido necrotico": [],
            "roi infetado": [],
            "roi tecido sao": [],
        }

        self.window._start_mask_submission({"comentario": "review"}, roi_data)

        snapshot = self.window._mask_worker.submit.call_args.args[0]
        self.assertEqual(snapshot.revision, "revision-1")
        self.assertEqual(dict(snapshot.annotations)["wound"], (1, 2, 3, 4, 5, 6))
        self.assertEqual(self.window._pending_mask_submission.job_id, "job-2")
        self.window.submeter_button.configure.assert_called_once_with(
            text="Cancelar geração",
            command=self.window._cancel_mask_submission,
            state="normal",
        )
        self.window._schedule_mask_result_poll.assert_called_once_with()
        self.window._mask_worker.cancel = Mock(return_value=True)

        self.window._cancel_mask_submission()

        self.window._mask_worker.cancel.assert_called_once_with("job-2")
        self.window.submeter_button.configure.assert_called_with(
            text="A cancelar…",
            state="disabled",
        )

    def test_stale_result_is_discarded_without_persisting(self):
        self.window._form_snapshot.return_value = ("changed",)
        result = MaskGenerationResult("job-1", "revision-1", b"mask-png", None)

        with patch("ComentarioEspecialista.messagebox.showwarning") as warning:
            self.window._finish_mask_submission(result)

        self.window.guardar_em_json.assert_not_called()
        self.window._reset_form_after_submission.assert_not_called()
        warning.assert_called_once()

    def test_mask_worker_failure_is_reported_without_persisting(self):
        result = MaskGenerationResult(
            "job-1",
            "revision-1",
            None,
            ValueError("invalid polygon"),
        )

        with patch("ComentarioEspecialista.messagebox.showerror") as error:
            self.window._finish_mask_submission(result)

        self.window.guardar_em_json.assert_not_called()
        self.window._reset_form_after_submission.assert_not_called()
        error.assert_called_once()

    def test_cancelled_generation_reports_no_save(self):
        result = MaskGenerationResult(
            "job-1",
            "revision-1",
            None,
            MaskGenerationCancelled("cancelled"),
        )

        with patch("ComentarioEspecialista.messagebox.showinfo") as info:
            self.window._finish_mask_submission(result)

        self.window.guardar_em_json.assert_not_called()
        self.window._reset_form_after_submission.assert_not_called()
        info.assert_called_once()


if __name__ == "__main__":
    unittest.main()
