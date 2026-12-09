import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from services.json_repository import (
    JsonRepository,
    JsonRepositoryError,
    RecordConflictError,
)


class JsonRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "record.json"
        self.repository = JsonRepository()
        self.path.write_text(
            json.dumps({"comentario": "original", "pu": "imutável", "custom": 9}),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_atomic_save_preserves_unknown_fields_and_creates_backup(self):
        self.repository.save(
            self.path,
            {"comentario": "atualizado", "roi da ferida": []},
        )
        saved = self.repository.load(self.path)
        self.assertEqual(saved["comentario"], "atualizado")
        self.assertEqual(saved["roi da ferida"], [])
        self.assertEqual(saved["pu"], "imutável")
        self.assertEqual(saved["custom"], 9)
        self.assertTrue(self.path.with_suffix(".json.bak").is_file())

    def test_load_reports_corruption_and_backup_can_be_recovered(self):
        self.repository.save(self.path, {"comentario": "guardado"})
        self.path.write_text("{", encoding="utf-8")
        with self.assertRaises(JsonRepositoryError):
            self.repository.load(self.path)
        recovered = self.repository.recover_from_backup(self.path)
        self.assertEqual(recovered["comentario"], "original")

    def test_restore_from_backup_preserves_damaged_file(self):
        self.repository.save(self.path, {"comentario": "versão recente"})
        self.path.write_text("{", encoding="utf-8")
        restored = self.repository.restore_from_backup(self.path)
        self.assertEqual(restored["comentario"], "original")
        self.assertEqual(self.repository.load(self.path)["comentario"], "original")
        corrupt_copies = list(Path(self.temp_dir.name).glob("*.corrupt"))
        self.assertEqual(len(corrupt_copies), 1)
        self.assertEqual(corrupt_copies[0].read_text(encoding="utf-8"), "{")

    def test_load_rejects_missing_invalid_encoding_and_non_object_json(self):
        with self.assertRaises(JsonRepositoryError):
            self.repository.load(Path(self.temp_dir.name) / "missing.json")

        self.path.write_bytes(b"\xff")
        with self.assertRaises(JsonRepositoryError):
            self.repository.load(self.path)

        self.path.write_text("[]", encoding="utf-8")
        with self.assertRaises(JsonRepositoryError):
            self.repository.load(self.path)

    def test_failed_serialization_keeps_original_json_intact(self):
        original = self.path.read_text(encoding="utf-8")
        with self.assertRaises(JsonRepositoryError):
            self.repository.save(self.path, {"non_serializable": object()})
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)

    def test_atomic_replace_failure_keeps_original_json_intact(self):
        original = self.path.read_text(encoding="utf-8")
        original_replace = os.replace

        def fail_target_replace(source, destination):
            if Path(destination) == self.path:
                raise OSError("simulated record replacement failure")
            return original_replace(source, destination)

        with patch(
            "services.json_repository.os.replace",
            side_effect=fail_target_replace,
        ):
            with self.assertRaises(JsonRepositoryError):
                self.repository.save(self.path, {"comentario": "novo"})
        self.assertEqual(self.path.read_text(encoding="utf-8"), original)
        self.assertTrue(self.path.with_suffix(".json.bak").is_file())

    def test_backup_replacement_failure_preserves_previous_backup(self):
        backup = self.path.with_suffix(".json.bak")
        previous_backup = b'{"comentario":"backup anterior"}'
        backup.write_bytes(previous_backup)
        original = self.path.read_bytes()
        original_replace = os.replace

        def fail_backup_replace(source, destination):
            if Path(destination) == backup:
                raise OSError("simulated backup failure")
            return original_replace(source, destination)

        with patch(
            "services.json_repository.os.replace",
            side_effect=fail_backup_replace,
        ):
            with self.assertRaises(JsonRepositoryError):
                self.repository.save(self.path, {"comentario": "novo"})

        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), previous_backup)

    def test_restore_requires_an_available_backup(self):
        with self.assertRaises(JsonRepositoryError):
            self.repository.restore_from_backup(Path(self.temp_dir.name) / "without-backup.json")

    def test_optimistic_version_check_prevents_lost_updates(self):
        opened_version = self.repository.fingerprint(self.path)
        self.path.write_text(
            json.dumps({"comentario": "alteração noutra instância"}),
            encoding="utf-8",
        )

        with self.assertRaises(RecordConflictError):
            self.repository.save_if_unchanged(
                self.path,
                {"comentario": "alteração local"},
                opened_version,
            )
        self.assertEqual(
            self.repository.load(self.path)["comentario"],
            "alteração noutra instância",
        )

    def test_optimistic_version_check_detects_new_record(self):
        new_record = Path(self.temp_dir.name) / "new.json"
        opened_version = self.repository.fingerprint(new_record)
        self.repository.save(new_record, {"comentario": "outra instância"})

        with self.assertRaises(RecordConflictError):
            self.repository.save_if_unchanged(
                new_record,
                {"comentario": "registo local"},
                opened_version,
            )

    def test_simultaneous_instances_allow_one_versioned_write_only(self):
        opened_version = self.repository.fingerprint(self.path)
        barrier = Barrier(2)

        def save_comment(comment):
            barrier.wait(timeout=5)
            try:
                self.repository.save_if_unchanged(
                    self.path,
                    {"comentario": comment},
                    opened_version,
                )
                return "saved"
            except RecordConflictError:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save_comment, ("primeira", "segunda")))

        self.assertCountEqual(results, ["saved", "conflict"])
        self.assertIn(self.repository.load(self.path)["comentario"], ("primeira", "segunda"))

    def test_explicit_empty_roi_is_persisted(self):
        self.repository.save(self.path, {"roi da ferida": []})
        self.assertIn("roi da ferida", self.repository.load(self.path))
        self.assertEqual(self.repository.load(self.path)["roi da ferida"], [])

    def test_new_photo_record_is_created_on_first_save_without_backup(self):
        new_record = Path(self.temp_dir.name) / "new-photo.json"
        self.repository.save(
            new_record,
            {"comentario": "", "roi da ferida": [], "roi infetado": []},
        )
        self.assertEqual(
            self.repository.load(new_record),
            {"comentario": "", "roi da ferida": [], "roi infetado": []},
        )
        self.assertFalse(new_record.with_suffix(".json.bak").exists())


if __name__ == "__main__":
    unittest.main()
