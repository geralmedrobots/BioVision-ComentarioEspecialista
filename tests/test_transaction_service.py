import hashlib
import io
import json
import multiprocessing
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from services.json_repository import JsonRepository
from services.mask_service import validate_mask_file
from services.transaction_service import (
    FileTransactionCommittedError,
    FileTransactionError,
    _rollback,
    commit_files,
    recover_transaction,
    transaction_journal_path,
)


def _recover_in_process(journal, started, finished, errors):
    started.set()
    try:
        recover_transaction(journal)
    except Exception as error:
        errors.put(repr(error))
    else:
        errors.put(None)
    finally:
        finished.set()


def _commit_in_process(journal, record, mask, mask_bytes, expected, ready, start, results):
    ready.put(True)
    start.wait(10)
    try:
        commit_files(
            journal,
            {record: b'{"revision":2}', mask: mask_bytes},
            expected_fingerprints={record: expected},
        )
    except FileTransactionError:
        results.put("conflict")
    else:
        results.put("saved")


def _race_recovery_and_commit(
    action, journal, record, mask, mask_bytes, expected, ready, start, results
):
    ready.put(True)
    start.wait(10)
    try:
        if action == "recover":
            recover_transaction(journal)
            results.put("recovered")
        else:
            commit_files(
                journal,
                {record: b'{"revision":3}', mask: mask_bytes},
                expected_fingerprints={record: expected},
            )
            results.put("saved")
    except FileTransactionError as error:
        results.put("pending_recovery" if action == "commit" else repr(error))


def _crash_during_first_output_replacement(journal, record, mask, mask_bytes):
    import services.transaction_service as transaction_service

    original_replace = transaction_service.os.replace

    def replace_then_exit(source, target):
        original_replace(source, target)
        if Path(target) == Path(record):
            import os

            os._exit(73)

    transaction_service.os.replace = replace_then_exit
    commit_files(
        journal,
        {record: b'{"revision":2}', mask: mask_bytes},
    )


def _crash_during_preparation(journal, record, mask, mask_bytes):
    import services.transaction_service as transaction_service

    original_fsync = transaction_service.os.fsync
    fsync_count = 0

    def fsync_then_exit(descriptor):
        nonlocal fsync_count
        fsync_count += 1
        if fsync_count == 1:
            import os

            os._exit(74)
        original_fsync(descriptor)

    transaction_service.os.fsync = fsync_then_exit
    commit_files(
        journal,
        {record: b'{"revision":2}', mask: mask_bytes},
    )


def _crash_during_transaction_rollback(journal, record, mask):
    import services.transaction_service as transaction_service

    original_replace = transaction_service.os.replace

    def replace_then_exit(source, target):
        original_replace(source, target)
        if Path(target) == Path(mask) and str(source).endswith(".rollback.tmp"):
            import os

            os._exit(76)

    transaction_service.os.replace = replace_then_exit
    recover_transaction(journal)


def _crash_during_backup_restore(backup, record, mask, account_path):
    import services.transaction_service as transaction_service
    from security.auth_service import AuthService
    from services.backup_service import restore_revision_backup

    auth_service = AuthService(account_path)
    session = auth_service.authenticate("admin", "a-very-long-password")
    original_replace = transaction_service.os.replace

    def replace_then_exit(source, target):
        original_replace(source, target)
        if Path(target) == Path(record):
            import os

            os._exit(78)

    transaction_service.os.replace = replace_then_exit
    restore_revision_backup(
        backup,
        record,
        mask,
        auth_service=auth_service,
        session=session,
    )


class FileTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name)
        self.record = self.folder / "photo.json"
        self.mask = self.folder / "photo_mixed_roi.png"
        self.journal = transaction_journal_path(self.record)
        self.record.write_bytes(b'{"version":1}')
        self.mask.write_bytes(b"old-mask")
        self.new_mask = self._valid_mask_bytes()

    @staticmethod
    def _valid_mask_bytes(color=(0, 0, 0)):
        buffer = io.BytesIO()
        Image.new("RGB", (640, 480), color).save(buffer, format="PNG")
        return buffer.getvalue()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_commit_updates_related_files_and_cleans_transaction_artifacts(self):
        commit_files(
            self.journal,
            {self.record: b'{"version":2}', self.mask: self.new_mask},
        )

        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)
        self.assertFalse(self.journal.exists())
        self.assertEqual(list(self.folder.glob("*.stage")), [])

    def test_record_mask_and_previous_json_commit_as_one_transaction(self):
        repository = JsonRepository()
        previous = self.record.read_bytes()
        version = repository.fingerprint(self.record)
        payload = repository.serialize_updates(
            self.record,
            {"comentario": "revisão gravada", "roi da ferida": []},
        )
        backup = self.record.with_suffix(".json.bak")

        commit_files(
            self.journal,
            {
                self.record: payload,
                self.mask: self.new_mask,
                backup: previous,
            },
            expected_fingerprints={self.record: version},
            validators={
                self.record: lambda path: repository.load(path),
                self.mask: validate_mask_file,
            },
        )

        self.assertEqual(repository.load(self.record)["comentario"], "revisão gravada")
        self.assertEqual(repository.recover_from_backup(self.record)["version"], 1)
        validate_mask_file(self.mask)

    def test_pre_commit_check_failure_keeps_previous_outputs(self):
        image = self.folder / "photo.png"
        image.write_bytes(b"input")
        previous_record = self.record.read_bytes()
        previous_mask = self.mask.read_bytes()

        def reject_identity_change():
            raise OSError("image identity changed")

        with self.assertRaises(FileTransactionError):
            commit_files(
                self.journal,
                {self.record: b'{"version":2}', self.mask: self.new_mask},
                lock_paths=(image,),
                pre_commit_check=reject_identity_change,
            )

        self.assertEqual(self.record.read_bytes(), previous_record)
        self.assertEqual(self.mask.read_bytes(), previous_mask)
        self.assertFalse(self.journal.exists())

    def test_commit_refuses_to_replace_a_pending_transaction_journal(self):
        self.journal.write_text("pending", encoding="utf-8")

        with self.assertRaisesRegex(FileTransactionError, "transação pendente"):
            commit_files(
                self.journal,
                {self.record: b'{"version":2}', self.mask: self.new_mask},
            )

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertEqual(self.journal.read_text(encoding="utf-8"), "pending")

    def test_post_commit_check_failure_rolls_back_json_and_mask(self):
        image = self.folder / "photo.png"
        image.write_bytes(b"input")
        previous_record = self.record.read_bytes()
        previous_mask = self.mask.read_bytes()

        def reject_replaced_image():
            raise OSError("image replaced during transaction")

        with self.assertRaises(FileTransactionError):
            commit_files(
                self.journal,
                {self.record: b'{"version":2}', self.mask: self.new_mask},
                lock_paths=(image,),
                post_commit_check=reject_replaced_image,
            )

        self.assertEqual(self.record.read_bytes(), previous_record)
        self.assertEqual(self.mask.read_bytes(), previous_mask)
        self.assertFalse(self.journal.exists())

    def test_failed_second_replacement_rolls_back_both_outputs(self):
        import services.transaction_service as transaction_service

        original_replace = transaction_service.os.replace
        fail_once = True

        def replace_with_one_failure(source, target):
            nonlocal fail_once
            if Path(target) == self.mask and fail_once:
                fail_once = False
                raise OSError("simulated write failure")
            return original_replace(source, target)

        with patch(
            "services.transaction_service.os.replace",
            side_effect=replace_with_one_failure,
        ):
            with self.assertRaises(FileTransactionError):
                commit_files(
                    self.journal,
                    {self.record: b'{"version":2}', self.mask: self.new_mask},
                )

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_journal_write_failure_preserves_previous_outputs(self):
        import services.transaction_service as transaction_service

        original_replace = transaction_service.os.replace

        def fail_journal_replace(source, target):
            if Path(target) == self.journal:
                raise OSError("simulated journal failure")
            return original_replace(source, target)

        with patch(
            "services.transaction_service.os.replace",
            side_effect=fail_journal_replace,
        ):
            with self.assertRaises(FileTransactionError):
                commit_files(
                    self.journal,
                    {self.record: b'{"version":2}', self.mask: self.new_mask},
                )

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_cleanup_failure_reports_that_outputs_were_committed(self):
        with patch(
            "services.transaction_service._cleanup",
            side_effect=OSError("simulated cleanup failure"),
        ):
            with self.assertRaises(FileTransactionCommittedError):
                commit_files(
                    self.journal,
                    {self.record: b'{"version":2}', self.mask: self.new_mask},
                )

        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)
        self.assertTrue(self.journal.exists())

        recover_transaction(self.journal)
        self.assertFalse(self.journal.exists())

    def test_rollback_failure_keeps_journal_for_later_recovery(self):
        import services.transaction_service as transaction_service

        original_replace = transaction_service.os.replace

        def fail_mask_replacement(source, target):
            if Path(target) == self.mask:
                raise OSError("simulated mask replacement failure")
            return original_replace(source, target)

        with (
            patch(
                "services.transaction_service.os.replace",
                side_effect=fail_mask_replacement,
            ),
            patch(
                "services.transaction_service._rollback",
                side_effect=OSError("simulated rollback failure"),
            ),
        ):
            with self.assertRaises(FileTransactionError):
                commit_files(
                    self.journal,
                    {self.record: b'{"version":2}', self.mask: self.new_mask},
                )

        self.assertTrue(self.journal.exists())
        recover_transaction(self.journal)
        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)

    def test_transaction_rejects_stale_record_before_replacing_outputs(self):
        expected = hashlib.sha256(self.record.read_bytes()).hexdigest()
        self.record.write_bytes(b'{"version":3}')

        with self.assertRaises(FileTransactionError):
            commit_files(
                self.journal,
                {self.record: b'{"version":2}', self.mask: self.new_mask},
                expected_fingerprints={self.record: expected},
            )

        self.assertEqual(self.record.read_bytes(), b'{"version":3}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_invalid_staged_json_rolls_back_without_changing_existing_outputs(self):
        with self.assertRaises(FileTransactionError):
            commit_files(
                self.journal,
                {self.record: b"{", self.mask: self.new_mask},
            )

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_invalid_json_mask_and_unsupported_outputs_are_rejected(self):
        unknown = self.folder / "notes.txt"
        invalid_outputs = (
            {self.record: b"[]"},
            {self.mask: b"not a PNG"},
            {unknown: b"unsupported"},
        )
        for outputs in invalid_outputs:
            with self.subTest(outputs=list(outputs)):
                with self.assertRaises(FileTransactionError):
                    commit_files(self.journal, outputs)
                self.assertFalse(self.journal.exists())

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(unknown.exists())

    def test_empty_or_cross_directory_transactions_are_rejected(self):
        with self.assertRaises(ValueError):
            commit_files(self.journal, {})

        with tempfile.TemporaryDirectory() as external:
            with self.assertRaises(ValueError):
                commit_files(
                    self.journal,
                    {
                        self.record: b'{"version":2}',
                        Path(external) / "outside.png": self.new_mask,
                    },
                )

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')

    def _prepare_interrupted_transaction(self, *, corrupt_stage=False):
        entries = []
        for target, new_content in (
            (self.record, b'{"version":2}'),
            (self.mask, self.new_mask),
        ):
            stage = self.folder / f".{target.name}.test.stage"
            backup = self.folder / f".{target.name}.test.backup"
            stage.write_bytes(new_content)
            shutil.copyfile(target, backup)
            entries.append(
                {
                    "target": str(target),
                    "stage": str(stage),
                    "backup": str(backup),
                    "backup_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
                    "sha256": hashlib.sha256(new_content).hexdigest(),
                    "existed": True,
                }
            )

        self.record.write_bytes(b'{"version":2}')
        if corrupt_stage:
            (self.folder / f".{self.mask.name}.test.stage").write_bytes(b"corrupt")
        self.journal.write_text(
            json.dumps({"version": 1, "entries": entries}),
            encoding="utf-8",
        )

    def _prepare_new_record_transaction(self, *, corrupt_stage=False):
        record_stage = self.folder / f".{self.record.name}.new.stage"
        mask_stage = self.folder / f".{self.mask.name}.new.stage"
        mask_backup = self.folder / f".{self.mask.name}.new.backup"
        record_content = b'{"revision":2}'
        mask_content = self.new_mask
        record_stage.write_bytes(record_content)
        mask_stage.write_bytes(mask_content)
        shutil.copyfile(self.mask, mask_backup)
        entries = [
            {
                "target": str(self.record),
                "stage": str(record_stage),
                "backup": None,
                "backup_sha256": None,
                "sha256": hashlib.sha256(record_content).hexdigest(),
                "existed": False,
            },
            {
                "target": str(self.mask),
                "stage": str(mask_stage),
                "backup": str(mask_backup),
                "backup_sha256": hashlib.sha256(mask_backup.read_bytes()).hexdigest(),
                "sha256": hashlib.sha256(mask_content).hexdigest(),
                "existed": True,
            },
        ]
        self.record.write_bytes(record_content)
        if corrupt_stage:
            mask_stage.write_bytes(b"corrupt")
        self.journal.write_text(
            json.dumps({"version": 1, "entries": entries}),
            encoding="utf-8",
        )

    def test_recovery_rolls_forward_a_prepared_transaction(self):
        self._prepare_interrupted_transaction()

        recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)
        self.assertFalse(self.journal.exists())

    def test_process_termination_during_replace_recovers_consistent_pair(self):
        context = multiprocessing.get_context("spawn")
        process = context.Process(
            target=_crash_during_first_output_replacement,
            args=(self.journal, self.record, self.mask, self.new_mask),
        )

        process.start()
        process.join(15)

        self.assertEqual(process.exitcode, 73)
        self.assertTrue(self.journal.exists())
        recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"revision":2}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)
        self.assertFalse(self.journal.exists())

    def test_process_termination_during_preparation_keeps_original_pair(self):
        context = multiprocessing.get_context("spawn")
        process = context.Process(
            target=_crash_during_preparation,
            args=(self.journal, self.record, self.mask, self.new_mask),
        )

        process.start()
        process.join(15)

        self.assertEqual(process.exitcode, 74)
        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())
        recover_transaction(self.journal)
        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")

    def test_process_termination_during_rollback_recovers_previous_pair(self):
        self._prepare_interrupted_transaction(corrupt_stage=True)
        context = multiprocessing.get_context("spawn")
        process = context.Process(
            target=_crash_during_transaction_rollback,
            args=(self.journal, self.record, self.mask),
        )

        process.start()
        process.join(15)

        self.assertEqual(process.exitcode, 76)
        self.assertTrue(self.journal.exists())
        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)
        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_process_termination_during_backup_restore_recovers_pair(self):
        from security.auth_service import AuthService
        from services.backup_service import create_revision_backup

        self.record.write_bytes(b'{"revision":1}')
        self.mask.write_bytes(self.new_mask)
        account_path = self.folder / "accounts.json"
        auth = AuthService(account_path)
        auth.provision_initial_administrator("admin", "a-very-long-password")
        backup = create_revision_backup(self.record, self.mask)
        self.record.write_bytes(b'{"revision":2}')
        self.mask.write_bytes(self._valid_mask_bytes((0, 255, 0)))

        context = multiprocessing.get_context("spawn")
        process = context.Process(
            target=_crash_during_backup_restore,
            args=(backup.directory, self.record, self.mask, account_path),
        )
        process.start()
        process.join(20)

        self.assertEqual(process.exitcode, 78)
        self.assertTrue(self.journal.exists())
        recover_transaction(self.journal)
        self.assertEqual(self.record.read_bytes(), b'{"revision":1}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)
        self.assertFalse(self.journal.exists())

    def test_recovery_rolls_back_if_a_required_stage_is_missing(self):
        self._prepare_interrupted_transaction()
        (self.folder / f".{self.mask.name}.test.stage").unlink()

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_invalid_journal_is_rejected_without_changing_outputs(self):
        self.journal.write_text(
            json.dumps({"version": 1, "entries": []}),
            encoding="utf-8",
        )

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertTrue(self.journal.exists())

    def test_journal_path_must_match_supported_record_name(self):
        with self.assertRaises(FileTransactionError):
            recover_transaction(self.folder / "invalid.journal")
        with self.assertRaises(FileTransactionError):
            recover_transaction(self.folder / "photo.txt.biovision-txn.json")

    def test_malformed_rollback_entries_are_rejected_before_mutation(self):
        for entries in (
            [{"target": str(self.record), "existed": True, "backup": None}],
            [
                {
                    "target": str(self.record),
                    "existed": True,
                    "backup": str(self.folder / "missing.backup"),
                }
            ],
        ):
            with self.subTest(entries=entries):
                with self.assertRaises(FileTransactionError):
                    _rollback(entries)
        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")

    def test_malformed_journal_entries_are_rejected_without_changing_outputs(self):
        cases = {
            "non-object-entry": lambda data: data["entries"].__setitem__(0, []),
            "unexpected-target": lambda data: data["entries"][0].update(
                target=str(self.folder / "unexpected.txt")
            ),
            "outside-target": lambda data: data["entries"][0].update(
                target=str(self.folder.parent / self.record.name)
            ),
            "malformed-stage-name": lambda data: data["entries"][0].update(
                stage=str(self.folder / "unexpected.stage")
            ),
            "stage-outside-folder": lambda data: data["entries"][0].update(
                stage=str(self.folder.parent / f".{self.record.name}.outside.stage")
            ),
            "non-string-stage": lambda data: data["entries"][0].update(stage=None),
            "malformed-backup-name": lambda data: data["entries"][0].update(
                backup=str(self.folder / "unexpected.backup")
            ),
            "malformed-stage-digest": lambda data: data["entries"][0].update(sha256="invalid"),
            "invalid-existed-state": lambda data: data["entries"][0].update(existed="yes"),
            "malformed-backup-digest": lambda data: data["entries"][0].update(
                backup_sha256="invalid"
            ),
            "duplicate-target": lambda data: data["entries"].append(dict(data["entries"][0])),
            "missing-mask-entry": lambda data: data["entries"].pop(),
        }

        for label, mutate in cases.items():
            with self.subTest(case=label):
                self._prepare_interrupted_transaction()
                payload = json.loads(self.journal.read_text(encoding="utf-8"))
                mutate(payload)
                self.journal.write_text(json.dumps(payload), encoding="utf-8")

                with self.assertRaises(FileTransactionError):
                    recover_transaction(self.journal)

                self.assertEqual(self.record.read_bytes(), b'{"version":2}')
                self.assertEqual(self.mask.read_bytes(), b"old-mask")
                self.assertTrue(self.journal.exists())

    def test_interrupted_creation_rolls_back_new_record_and_preserves_old_mask(self):
        self._prepare_new_record_transaction(corrupt_stage=True)

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertFalse(self.record.exists())
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_legacy_journal_without_backup_hash_can_remove_new_record(self):
        self._prepare_new_record_transaction(corrupt_stage=True)
        payload = json.loads(self.journal.read_text(encoding="utf-8"))
        for entry in payload["entries"]:
            entry.pop("backup_sha256")
        self.journal.write_text(json.dumps(payload), encoding="utf-8")

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertFalse(self.record.exists())
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_corrupted_stage_rolls_back_to_previous_valid_files(self):
        self._prepare_interrupted_transaction(corrupt_stage=True)

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_corrupted_rollback_backup_preserves_pair_and_journal(self):
        self._prepare_interrupted_transaction(corrupt_stage=True)
        record_backup = next(self.folder.glob(f".{self.record.name}.*.backup"))
        record_backup.write_bytes(b"damaged backup")

        with self.assertRaisesRegex(FileTransactionError, "journal foram preservados"):
            recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertTrue(self.journal.is_file())

    def test_invalid_rollback_backup_fingerprint_preserves_outputs(self):
        self._prepare_interrupted_transaction(corrupt_stage=True)
        journal_data = json.loads(self.journal.read_text(encoding="utf-8"))
        journal_data["entries"][0]["backup_sha256"] = None
        self.journal.write_text(json.dumps(journal_data), encoding="utf-8")

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertTrue(self.journal.is_file())

    def test_legacy_journal_without_backup_fingerprints_remains_recoverable(self):
        self._prepare_interrupted_transaction(corrupt_stage=True)
        journal_data = json.loads(self.journal.read_text(encoding="utf-8"))
        for entry in journal_data["entries"]:
            entry.pop("backup_sha256")
        self.journal.write_text(json.dumps(journal_data), encoding="utf-8")

        with self.assertRaises(FileTransactionError):
            recover_transaction(self.journal)

        self.assertEqual(self.record.read_bytes(), b'{"version":1}')
        self.assertEqual(self.mask.read_bytes(), b"old-mask")
        self.assertFalse(self.journal.exists())

    def test_recovery_holds_record_lock_until_completion(self):
        self._prepare_interrupted_transaction()
        context = multiprocessing.get_context("spawn")
        started = context.Event()
        finished = context.Event()
        errors = context.Queue()
        process = context.Process(
            target=_recover_in_process,
            args=(self.journal, started, finished, errors),
        )

        with JsonRepository._exclusive_lock(self.record):
            process.start()
            self.assertTrue(started.wait(5))
            self.assertFalse(finished.wait(0.3))

        self.assertTrue(finished.wait(10))
        process.join(10)
        self.assertEqual(process.exitcode, 0)
        self.assertIsNone(errors.get(timeout=5))
        self.assertEqual(self.record.read_bytes(), b'{"version":2}')
        self.assertEqual(self.mask.read_bytes(), self.new_mask)

    def test_recovery_and_annotation_save_cannot_overwrite_each_other(self):
        self._prepare_interrupted_transaction()
        context = multiprocessing.get_context("spawn")
        ready = context.Queue()
        start = context.Event()
        results = context.Queue()
        expected = JsonRepository.fingerprint(self.record)
        next_mask = self._valid_mask_bytes((0, 255, 0))
        processes = [
            context.Process(
                target=_race_recovery_and_commit,
                args=(
                    action,
                    self.journal,
                    self.record,
                    self.mask,
                    next_mask,
                    expected,
                    ready,
                    start,
                    results,
                ),
            )
            for action in ("recover", "commit")
        ]

        for process in processes:
            process.start()
        self.assertTrue(ready.get(timeout=10))
        self.assertTrue(ready.get(timeout=10))
        start.set()
        outcomes = [results.get(timeout=15), results.get(timeout=15)]
        for process in processes:
            process.join(10)
            self.assertEqual(process.exitcode, 0)

        self.assertIn("recovered", outcomes)
        self.assertIn(
            set(outcomes),
            ({"recovered", "pending_recovery"}, {"recovered", "saved"}),
        )
        if "saved" in outcomes:
            self.assertEqual(self.record.read_bytes(), b'{"revision":3}')
            self.assertEqual(self.mask.read_bytes(), next_mask)
        else:
            self.assertEqual(self.record.read_bytes(), b'{"version":2}')
            self.assertEqual(self.mask.read_bytes(), self.new_mask)
        self.assertFalse(self.journal.exists())
        self.assertEqual(list(self.folder.glob("*.stage")), [])
        self.assertEqual(list(self.folder.glob("*.backup")), [])

    def test_multiprocess_saves_detect_conflict_instead_of_lost_update(self):
        context = multiprocessing.get_context("spawn")
        ready = context.Queue()
        start = context.Event()
        results = context.Queue()
        expected = JsonRepository.fingerprint(self.record)
        processes = [
            context.Process(
                target=_commit_in_process,
                args=(
                    self.journal,
                    self.record,
                    self.mask,
                    self.new_mask,
                    expected,
                    ready,
                    start,
                    results,
                ),
            )
            for _ in range(2)
        ]

        for process in processes:
            process.start()
        self.assertTrue(ready.get(timeout=10))
        self.assertTrue(ready.get(timeout=10))
        start.set()
        outcomes = [results.get(timeout=15), results.get(timeout=15)]
        for process in processes:
            process.join(10)
            self.assertEqual(process.exitcode, 0)

        self.assertCountEqual(outcomes, ["saved", "conflict"])
        self.assertIn(self.record.read_bytes(), (b'{"revision":2}',))
        validate_mask_file(self.mask)


if __name__ == "__main__":
    unittest.main()
