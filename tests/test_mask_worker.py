import threading
import time
import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image

import services.mask_worker as mask_worker
from services.mask_service import MASK_COLORS, validate_mask_bytes
from services.mask_worker import (
    MaskGenerationCancelled,
    MaskGenerationSnapshot,
    MaskGenerationWorker,
)


class MaskWorkerTests(unittest.TestCase):
    def test_snapshot_is_immutable_and_mask_keeps_revision_and_category_color(self):
        polygon = [2, 2, 10, 2, 10, 10, 2, 10]
        snapshot = MaskGenerationSnapshot.from_annotations(
            "revision-7",
            {"wound": polygon},
            image_size=(20, 12),
            export_size=(20, 12),
        )
        polygon[0] = 15

        self.assertEqual(snapshot.annotations[1], ("wound", (2, 2, 10, 2, 10, 10, 2, 10)))
        worker = MaskGenerationWorker()
        try:
            job_id = worker.submit(snapshot)
            result = self._wait_for_result(worker)
        finally:
            worker.shutdown()

        self.assertEqual(result.job_id, job_id)
        self.assertEqual(result.revision, "revision-7")
        self.assertIsNone(result.error)
        self.assertIsNotNone(result.content)
        validate_mask_bytes(result.content, size=(20, 12))
        with Image.open(BytesIO(result.content)) as mask:
            self.assertEqual(mask.getpixel((5, 5)), MASK_COLORS["wound"])

    def test_worker_rejects_duplicate_jobs_and_publishes_invalid_input_error(self):
        snapshot = MaskGenerationSnapshot.from_annotations(
            "revision-8",
            {"wound": [1, 2, 3]},
            image_size=(20, 12),
            export_size=(20, 12),
        )
        worker = MaskGenerationWorker()
        try:
            worker.submit(snapshot)
            with self.assertRaisesRegex(RuntimeError, "geração de máscara em curso"):
                worker.submit(snapshot)
            result = self._wait_for_result(worker)
        finally:
            worker.shutdown()

        self.assertEqual(result.revision, "revision-8")
        self.assertIsNone(result.content)
        self.assertIsInstance(result.error, ValueError)

    def test_unknown_roi_category_is_rejected_when_freezing_snapshot(self):
        with self.assertRaisesRegex(ValueError, "categorias ROI desconhecidas"):
            MaskGenerationSnapshot.from_annotations("revision-9", {"other": []})

    def test_running_generation_can_be_cancelled_without_publishing_a_mask(self):
        entered = threading.Event()
        release = threading.Event()
        original_create_mask = mask_worker.create_mask

        def wait_then_create(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("Timed out in mask cancellation test.")
            return original_create_mask(*args)

        snapshot = MaskGenerationSnapshot.from_annotations(
            "revision-10",
            {"wound": [2, 2, 10, 2, 10, 10]},
            image_size=(20, 12),
            export_size=(20, 12),
        )
        worker = MaskGenerationWorker()
        try:
            with patch("services.mask_worker.create_mask", side_effect=wait_then_create):
                job_id = worker.submit(snapshot)
                self.assertTrue(entered.wait(5))
                self.assertTrue(worker.cancel(job_id))
                release.set()
                result = self._wait_for_result(worker)
        finally:
            release.set()
            worker.shutdown()

        self.assertEqual(result.job_id, job_id)
        self.assertIsNone(result.content)
        self.assertIsInstance(result.error, MaskGenerationCancelled)

    @staticmethod
    def _wait_for_result(worker):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            results = worker.poll()
            if results:
                return results[0]
            time.sleep(0.01)
        raise AssertionError("Mask worker did not publish a result.")


if __name__ == "__main__":
    unittest.main()
