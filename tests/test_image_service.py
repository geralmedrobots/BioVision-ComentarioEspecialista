import json
import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from security.auth_service import AuthorizationError, AuthService, Role
from services.image_service import (
    AmbiguousImageRecordError,
    ImageAssociationError,
    ImageIdentityConflictError,
    ImageRecordRegistry,
    PhotoIndex,
    _image_fingerprint,
    fit_image_to_viewport,
    is_record_reviewed,
    list_photos,
    load_thumbnail,
    resolve_photo_paths,
)


def _admin_auth(folder: Path):
    service = AuthService(folder / ".biovision-accounts.json")
    service.provision_initial_administrator("admin", "a-very-long-password")
    return service, service.authenticate("admin", "a-very-long-password")


def _resolve_photo_after_shared_manifest_read(folder, photo_name, ready, start, results):
    registry = ImageRecordRegistry(folder)
    original_load = registry._load

    def coordinated_load():
        associations = original_load()
        ready.put(True)
        if not start.wait(10):
            raise TimeoutError("Timed out waiting for concurrent registry test.")
        return associations

    registry._load = coordinated_load
    try:
        paths = registry.resolve_all([photo_name])[0][photo_name]
    except ImageAssociationError:
        results.put("conflict")
    except Exception as error:
        results.put(f"unexpected:{type(error).__name__}:{error}")
    else:
        results.put(f"resolved:{paths.image_id}")


class ImageServiceTests(unittest.TestCase):
    def test_lists_all_supported_photos_without_requiring_json(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in (
                "photo-b.JPG",
                "photo-a.png",
                "photo-c.webp",
                "photo-d.tiff",
                "notes.json",
                "photo-a_mixed_roi.png",
            ):
                (folder / name).write_bytes(b"test")

            self.assertEqual(
                list_photos(folder),
                ["photo-a.png", "photo-b.JPG", "photo-c.webp", "photo-d.tiff"],
            )

    def test_empty_directory_returns_no_photos(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(list_photos(directory), [])

    def test_missing_directory_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(OSError):
                list_photos(Path(directory) / "missing")

    def test_same_stem_images_get_distinct_deterministic_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in ("wound01.png", "wound01.jpg", "wound01.webp"):
                (folder / name).write_bytes(b"image")

            paths = [
                resolve_photo_paths(folder, name)
                for name in (
                    "wound01.png",
                    "wound01.jpg",
                    "wound01.webp",
                )
            ]

            self.assertEqual(len({path.record for path in paths}), 3)
            self.assertEqual(len({path.mask for path in paths}), 3)
            self.assertTrue(all(path.has_stem_collision for path in paths))

    def test_legacy_record_collision_is_never_assigned_automatically(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "wound01.png").touch()
            (folder / "wound01.JPG").touch()
            (folder / "wound01.json").write_text("{}", encoding="utf-8")

            with self.assertRaises(AmbiguousImageRecordError):
                resolve_photo_paths(folder, "wound01.png")

    def test_case_and_multiple_dots_are_handled_deterministically(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "Wound.final.PNG").touch()
            (folder / "wound.final.jpg").touch()
            first = resolve_photo_paths(folder, "Wound.final.PNG")
            second = resolve_photo_paths(folder, "wound.final.jpg")

            self.assertEqual(first.record.name, "Wound.final.PNG.json")
            self.assertEqual(second.record.name, "wound.final.jpg.json")
            self.assertNotEqual(first.mask, second.mask)

    def test_explicit_image_record_remains_stable_when_collision_disappears(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            conflict = folder / "a.jpg"
            explicit_record = folder / "a.png.json"
            image.touch()
            conflict.touch()
            explicit_record.write_text('{"record": "png"}', encoding="utf-8")

            index = PhotoIndex.from_directory(folder)
            while_conflicting = resolve_photo_paths(folder, image.name, photos=index)
            conflict.unlink()
            after_removal = resolve_photo_paths(folder, image.name)

            self.assertEqual(while_conflicting.record, explicit_record)
            self.assertEqual(after_removal.record, explicit_record)
            self.assertEqual(after_removal.mask.name, "a.png_mixed_roi.png")

    def test_legacy_record_association_survives_collision_changes_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            legacy_record = folder / "a.json"
            image.touch()
            legacy_record.write_text('{"record": "png"}', encoding="utf-8")

            first = resolve_photo_paths(folder, image.name)
            conflict = folder / "a.jpg"
            conflict.touch()
            after_addition = resolve_photo_paths(folder, image.name)
            other_image = resolve_photo_paths(folder, conflict.name)

            self.assertEqual(first.image_id, after_addition.image_id)
            self.assertEqual(first.record, after_addition.record)
            self.assertEqual(other_image.record.name, "a.jpg.json")

            conflict.unlink()
            after_removal = resolve_photo_paths(folder, image.name)
            restarted = ImageRecordRegistry(folder).resolve_all(
                [image.name],
                index=PhotoIndex.from_names([image.name]),
            )[0][image.name]
            self.assertEqual(after_removal.image_id, first.image_id)
            self.assertEqual(restarted.record, first.record)

    def test_image_rename_migrates_persistent_identity_and_record(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "before.png"
            original.touch()
            (folder / "before.json").write_text("{}", encoding="utf-8")
            before = resolve_photo_paths(folder, original.name)

            renamed = folder / "after.png"
            original.rename(renamed)
            after = resolve_photo_paths(folder, renamed.name)
            restarted = resolve_photo_paths(folder, renamed.name)

            self.assertEqual(after.image_id, before.image_id)
            self.assertEqual(after.record, before.record)
            self.assertEqual(restarted.image_id, before.image_id)

    def test_rename_preserves_json_mask_pair_and_annotation_history(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "wound.final.PNG"
            original.write_bytes(b"synthetic-image-content")
            before = resolve_photo_paths(folder, original.name)
            before.record.write_text('{"comment": "history"}', encoding="utf-8")
            Image.new("RGB", (640, 480), (0, 0, 0)).save(before.mask)
            image_id = before.image_id

            renamed = folder / "lesao.final.PNG"
            original.rename(renamed)
            after = resolve_photo_paths(folder, renamed.name)

            self.assertEqual(after.image_id, image_id)
            self.assertEqual(after.record, before.record)
            self.assertEqual(after.mask, before.mask)
            self.assertEqual(
                after.record.read_text(encoding="utf-8"),
                '{"comment": "history"}',
            )
            self.assertTrue(after.mask.is_file())

    def test_v04_association_survives_posix_rename_with_mutable_ctime(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "before.image.png"
            original.write_bytes(b"synthetic-image-content")
            paths = resolve_photo_paths(folder, original.name)
            manifest_path = folder / ImageRecordRegistry.MANIFEST_NAME
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            association = manifest["associations"][original.name.casefold()]
            stat_result = original.stat()
            association["file_identity"] = (
                f"{stat_result.st_dev}:{stat_result.st_ino}:{stat_result.st_size}:"
                f"{stat_result.st_mtime_ns}:{stat_result.st_ctime_ns}"
            )
            association.pop("identity_version")
            association.pop("content_sha256")
            manifest["version"] = 1
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            renamed = folder / "after.image.png"
            original.rename(renamed)
            migrated = resolve_photo_paths(folder, renamed.name)
            persisted = json.loads(manifest_path.read_text(encoding="utf-8"))

            self.assertEqual(migrated.image_id, paths.image_id)
            self.assertEqual(migrated.record, paths.record)
            self.assertEqual(
                persisted["associations"][renamed.name.casefold()]["identity_version"],
                2,
            )

    def test_replacing_same_name_with_different_content_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.write_bytes(b"original")
            original_paths = resolve_photo_paths(folder, image.name)
            image.write_bytes(b"replaced")

            with self.assertRaises(ImageIdentityConflictError):
                resolve_photo_paths(folder, image.name)

            self.assertTrue(original_paths.record.parent.exists())

    def test_replacing_with_same_size_and_restored_mtime_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "same-size.jpg"
            image.write_bytes(b"first-data")
            original_paths = resolve_photo_paths(folder, image.name)
            original_stat = image.stat()
            image.write_bytes(b"other-data")
            os.utime(image, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))

            with self.assertRaises(ImageIdentityConflictError):
                resolve_photo_paths(folder, image.name)

            self.assertEqual(
                original_paths.image_id,
                ImageRecordRegistry(folder)._associations[image.name.casefold()]["image_id"],
            )

    def test_replacement_with_identical_bytes_but_new_file_identity_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "identical.png"
            image.write_bytes(b"same-image-content")
            original_paths = resolve_photo_paths(folder, image.name)
            replacement = folder / "replacement.tmp"
            replacement.write_bytes(image.read_bytes())
            os.replace(replacement, image)

            with self.assertRaises(ImageIdentityConflictError):
                resolve_photo_paths(folder, image.name)

            self.assertTrue(original_paths.record.parent.exists())

    def test_open_image_replacement_is_detected_before_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "open.png"
            image.write_bytes(b"original")
            registry = ImageRecordRegistry(folder)
            photo = registry.resolve_all([image.name])[0][image.name]
            image.write_bytes(b"changed")

            with self.assertRaises(ImageIdentityConflictError):
                registry.verify_photo(photo)

    def test_conflict_details_expose_existing_record_and_mask_without_editing_them(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.write_bytes(b"original")
            original = resolve_photo_paths(folder, image.name)
            original.record.write_text('{"comment": "history"}', encoding="utf-8")
            original.mask.write_bytes(b"mask-history")
            image.write_bytes(b"replacement")

            registry = ImageRecordRegistry(folder)
            details = registry.conflict_details(image.name)

            self.assertEqual(details["image_id"], original.image_id)
            self.assertEqual(details["record_name"], original.record.name)
            self.assertTrue(details["record_exists"])
            self.assertTrue(details["mask_exists"])
            self.assertEqual(
                original.record.read_text(encoding="utf-8"),
                '{"comment": "history"}',
            )
            self.assertEqual(original.mask.read_bytes(), b"mask-history")

    def test_reassociation_requires_explicit_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, session = _admin_auth(folder)
            image = folder / "a.png"
            image.write_bytes(b"original")
            resolve_photo_paths(folder, image.name)
            image.write_bytes(b"replacement")
            registry = ImageRecordRegistry(folder)

            with self.assertRaises(ImageIdentityConflictError):
                registry.reassociate_photo(
                    image.name,
                    action="existing_record",
                    confirmed=False,
                    auth_service=auth_service,
                    session=session,
                )

    def test_image_reassociation_requires_authorized_role(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, administrator = _admin_auth(folder)
            auth_service.create_user(
                administrator,
                "reviewer",
                "reviewer-long-password",
                Role.REVIEWER,
            )
            reviewer = auth_service.authenticate("reviewer", "reviewer-long-password")
            image = folder / "a.png"
            image.write_bytes(b"original")
            resolve_photo_paths(folder, image.name)
            image.write_bytes(b"replacement")
            registry = ImageRecordRegistry(folder)
            manifest_before = registry.manifest_path.read_bytes()

            with self.assertRaises(AuthorizationError):
                registry.reassociate_photo(
                    image.name,
                    action="new_record",
                    confirmed=True,
                    auth_service=auth_service,
                    session=reviewer,
                )

            self.assertEqual(registry.manifest_path.read_bytes(), manifest_before)

    def test_explicit_reassociation_to_existing_record_preserves_history(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, session = _admin_auth(folder)
            image = folder / "a.png"
            image.write_bytes(b"original")
            original = resolve_photo_paths(folder, image.name)
            original.record.write_text('{"comment": "history"}', encoding="utf-8")
            original.mask.write_bytes(b"mask-history")
            image.write_bytes(b"replacement")
            registry = ImageRecordRegistry(folder)

            reassociated = registry.reassociate_photo(
                image.name,
                action="existing_record",
                confirmed=True,
                auth_service=auth_service,
                session=session,
            )
            restarted = resolve_photo_paths(folder, image.name)

            self.assertEqual(reassociated.image_id, original.image_id)
            self.assertEqual(reassociated.record, original.record)
            self.assertEqual(restarted.image_id, original.image_id)
            self.assertEqual(
                original.record.read_text(encoding="utf-8"),
                '{"comment": "history"}',
            )
            self.assertEqual(original.mask.read_bytes(), b"mask-history")

    def test_explicit_new_record_keeps_old_json_and_mask_unmodified(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, session = _admin_auth(folder)
            image = folder / "a.png"
            image.write_bytes(b"original")
            original = resolve_photo_paths(folder, image.name)
            original.record.write_text('{"comment": "history"}', encoding="utf-8")
            original.mask.write_bytes(b"mask-history")
            image.write_bytes(b"replacement")
            registry = ImageRecordRegistry(folder)

            reassociated = registry.reassociate_photo(
                image.name,
                action="new_record",
                confirmed=True,
                auth_service=auth_service,
                session=session,
            )
            restarted = resolve_photo_paths(folder, image.name)

            self.assertNotEqual(reassociated.image_id, original.image_id)
            self.assertNotEqual(reassociated.record, original.record)
            self.assertNotEqual(reassociated.mask, original.mask)
            self.assertEqual(restarted.record, reassociated.record)
            self.assertFalse(reassociated.record.exists())
            self.assertEqual(
                original.record.read_text(encoding="utf-8"),
                '{"comment": "history"}',
            )
            self.assertEqual(original.mask.read_bytes(), b"mask-history")

    def test_previous_association_can_be_restored_without_touching_record_files(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, session = _admin_auth(folder)
            image = folder / "a.png"
            image.write_bytes(b"original")
            original = resolve_photo_paths(folder, image.name)
            original.record.write_text('{"comment": "history"}', encoding="utf-8")
            original.mask.write_bytes(b"mask-history")
            image.write_bytes(b"replacement")
            registry = ImageRecordRegistry(folder)
            current = registry.reassociate_photo(
                image.name,
                action="new_record",
                confirmed=True,
                auth_service=auth_service,
                session=session,
            )

            restored = ImageRecordRegistry(folder).restore_previous_association(
                image.name,
                confirmed=True,
                auth_service=auth_service,
                session=session,
            )
            after_restart = ImageRecordRegistry(folder)

            self.assertNotEqual(current.image_id, original.image_id)
            self.assertEqual(restored.image_id, original.image_id)
            self.assertEqual(restored.record, original.record)
            self.assertFalse(after_restart.has_previous_association(image.name))
            with self.assertRaises(ImageIdentityConflictError):
                resolve_photo_paths(folder, image.name)
            self.assertEqual(
                original.record.read_text(encoding="utf-8"),
                '{"comment": "history"}',
            )
            self.assertEqual(original.mask.read_bytes(), b"mask-history")

    def test_association_restore_requires_confirmation_and_existing_history(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, session = _admin_auth(folder)
            image = folder / "a.png"
            image.write_bytes(b"original")
            registry = ImageRecordRegistry(folder)
            registry.resolve_all([image.name])

            with self.assertRaises(ImageIdentityConflictError):
                registry.restore_previous_association(
                    image.name,
                    confirmed=True,
                    auth_service=auth_service,
                    session=session,
                )
            with self.assertRaises(ImageIdentityConflictError):
                registry.restore_previous_association(
                    image.name,
                    confirmed=False,
                    auth_service=auth_service,
                    session=session,
                )

    def test_reassociation_rejects_stale_concurrent_registry(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            auth_service, session = _admin_auth(folder)
            image = folder / "a.png"
            image.write_bytes(b"original")
            resolve_photo_paths(folder, image.name)
            image.write_bytes(b"replacement")
            first = ImageRecordRegistry(folder)
            stale = ImageRecordRegistry(folder)

            first.reassociate_photo(
                image.name,
                action="existing_record",
                confirmed=True,
                auth_service=auth_service,
                session=session,
            )
            with self.assertRaises(ImageIdentityConflictError):
                stale.reassociate_photo(
                    image.name,
                    action="new_record",
                    confirmed=True,
                    auth_service=auth_service,
                    session=session,
                )

    def test_two_processes_cannot_create_conflicting_image_associations(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "wound.png"
            Image.new("RGB", (4, 4), (120, 80, 40)).save(image)
            context = multiprocessing.get_context("spawn")
            ready = context.Queue()
            start = context.Event()
            results = context.Queue()
            processes = [
                context.Process(
                    target=_resolve_photo_after_shared_manifest_read,
                    args=(folder, image.name, ready, start, results),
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

            self.assertEqual(sum(value.startswith("resolved:") for value in outcomes), 1)
            self.assertEqual(outcomes.count("conflict"), 1)
            manifest = json.loads(
                (folder / ImageRecordRegistry.MANIFEST_NAME).read_text(encoding="utf-8")
            )
            associations = manifest["associations"]
            self.assertEqual(len(associations), 1)
            self.assertEqual(associations["wound.png"]["image_name"], image.name)

    def test_case_only_rename_keeps_existing_record_association(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "wound.final.PNG"
            original.touch()
            before = resolve_photo_paths(folder, original.name)

            renamed = folder / "Wound.final.PNG"
            original.rename(renamed)
            after = resolve_photo_paths(folder, renamed.name)

            self.assertEqual(after.image_id, before.image_id)
            self.assertEqual(after.record, before.record)

    def test_unicode_filename_and_uppercase_extension_keep_stable_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "lesão.área.01.PNG"
            image.touch()

            first = resolve_photo_paths(folder, image.name)
            second = resolve_photo_paths(folder, image.name)

            self.assertEqual(first.image_id, second.image_id)
            self.assertEqual(first.record.name, "lesão.área.01.json")

    def test_corrupted_association_manifest_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            manifest = folder / ImageRecordRegistry.MANIFEST_NAME
            manifest.write_text("{invalid", encoding="utf-8")

            with self.assertRaises(ImageAssociationError):
                ImageRecordRegistry(folder)

    def test_invalid_association_manifest_shapes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.write_bytes(b"image")
            resolve_photo_paths(folder, image.name)
            manifest_path = folder / ImageRecordRegistry.MANIFEST_NAME
            valid_entry = json.loads(manifest_path.read_text(encoding="utf-8"))["associations"][
                "a.png"
            ]

            invalid_manifests = [
                [],
                {"version": 3, "associations": {}},
                {"version": 2, "associations": []},
                {"version": 2, "associations": {1: valid_entry}},
                {"version": 2, "associations": {"a.png": []}},
            ]
            invalid_entries = [
                {"image_name": 1},
                {**valid_entry, "image_name": "b.png"},
                {**valid_entry, "image_id": 1},
                {**valid_entry, "record": 1},
                {**valid_entry, "mask": 1},
                {**valid_entry, "file_identity": 1},
                {**valid_entry, "identity_version": True},
                {**valid_entry, "identity_version": 3},
                {**valid_entry, "content_sha256": "invalid"},
                {**valid_entry, "previous_associations": {}},
                {**valid_entry, "image_name": "../escape.png"},
                {**valid_entry, "record": "../escape.json"},
                {**valid_entry, "mask": "invalid.png"},
                {**valid_entry, "image_id": "not-a-uuid"},
            ]
            invalid_manifests.extend(
                {"version": 2, "associations": {"a.png": entry}} for entry in invalid_entries
            )
            duplicate_record = {
                **valid_entry,
                "image_name": "b.png",
                "image_id": "0a0953afab6c48f6a0a9fba35c942ab3",
            }
            invalid_manifests.append(
                {
                    "version": 2,
                    "associations": {"a.png": valid_entry, "b.png": duplicate_record},
                }
            )

            for invalid_manifest in invalid_manifests:
                with self.subTest(manifest=invalid_manifest):
                    with self.assertRaises(ImageAssociationError):
                        ImageRecordRegistry._validate(invalid_manifest)

    def test_invalid_previous_association_shapes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.write_bytes(b"image")
            resolve_photo_paths(folder, image.name)
            manifest_path = folder / ImageRecordRegistry.MANIFEST_NAME
            valid_entry = json.loads(manifest_path.read_text(encoding="utf-8"))["associations"][
                "a.png"
            ]
            valid_previous = {
                key: value for key, value in valid_entry.items() if key != "previous_associations"
            }
            invalid_previous = [
                [],
                {**valid_previous, "image_name": 1},
                {**valid_previous, "image_id": 1},
                {**valid_previous, "record": 1},
                {**valid_previous, "mask": 1},
                {**valid_previous, "file_identity": 1},
                {**valid_previous, "identity_version": True},
                {**valid_previous, "identity_version": 3},
                {**valid_previous, "content_sha256": "invalid"},
                {**valid_previous, "image_name": "../escape.png"},
                {**valid_previous, "record": "../escape.json"},
                {**valid_previous, "mask": "invalid.png"},
                {**valid_previous, "image_id": "not-a-uuid"},
            ]

            for previous in invalid_previous:
                with self.subTest(previous=previous):
                    entry = {**valid_entry, "previous_associations": [previous]}
                    with self.assertRaises(ImageAssociationError):
                        ImageRecordRegistry._validate(
                            {"version": 2, "associations": {"a.png": entry}}
                        )

    def test_image_fingerprint_rejects_missing_or_changing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            missing = folder / "missing.png"
            with self.assertRaises(ImageIdentityConflictError):
                _image_fingerprint(missing)

            image = folder / "changing.png"
            image.write_bytes(b"image")
            stat_result = image.stat()
            stable = SimpleNamespace(
                st_dev=stat_result.st_dev,
                st_ino=stat_result.st_ino,
                st_size=stat_result.st_size,
                st_mtime_ns=stat_result.st_mtime_ns,
            )
            changed = SimpleNamespace(
                st_dev=stat_result.st_dev,
                st_ino=stat_result.st_ino + 1,
                st_size=stat_result.st_size,
                st_mtime_ns=stat_result.st_mtime_ns,
            )
            with patch("services.image_service.os.fstat", side_effect=[stable, changed]):
                with self.assertRaises(ImageIdentityConflictError):
                    _image_fingerprint(image)

    def test_manifest_replace_failure_keeps_previous_index_and_cleans_temp_file(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.write_bytes(b"image")
            registry = ImageRecordRegistry(folder)
            registry.resolve_all([image.name])
            key = image.name.casefold()
            current = registry._associations[key]
            replacement = {**current, "content_sha256": "0" * 64}
            original_manifest = registry.manifest_path.read_bytes()

            with patch("services.image_service.os.replace", side_effect=OSError("disk error")):
                with self.assertRaises(ImageAssociationError):
                    registry._save({}, {}, {key: (current, replacement)})

            self.assertEqual(registry.manifest_path.read_bytes(), original_manifest)
            self.assertEqual(list(folder.glob(f".{registry.MANIFEST_NAME}.*.tmp")), [])

    def test_verification_rejects_removed_association(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.write_bytes(b"image")
            registry = ImageRecordRegistry(folder)
            photo = registry.resolve_all([image.name])[0][image.name]
            key = image.name.casefold()
            registry._save({}, {key: registry._associations[key]})

            with self.assertRaises(ImageIdentityConflictError):
                registry.verify_photo(photo)

    def test_invalid_previous_association_fingerprint_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            image = folder / "a.png"
            image.touch()
            resolve_photo_paths(folder, image.name)
            manifest = folder / ImageRecordRegistry.MANIFEST_NAME
            data = json.loads(manifest.read_text(encoding="utf-8"))
            association = data["associations"]["a.png"]
            data["associations"]["a.png"]["previous_associations"] = [
                {
                    **association,
                    "content_sha256": "not-a-valid-fingerprint",
                    "identity_version": 2,
                }
            ]
            manifest.write_text(json.dumps(data), encoding="utf-8")

            with self.assertRaises(ImageAssociationError):
                ImageRecordRegistry(folder)

    def test_manifest_update_rejects_duplicate_record_association(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "a.png").touch()
            (folder / "b.png").touch()
            registry = ImageRecordRegistry(folder)
            registry.resolve_all(["a.png", "b.png"])
            first = registry._associations["a.png"]
            second = registry._associations["b.png"]
            conflicting = {**second, "record": first["record"]}
            manifest = folder / ImageRecordRegistry.MANIFEST_NAME
            original_manifest = manifest.read_bytes()

            with self.assertRaises(ImageAssociationError):
                registry._save(
                    {},
                    {},
                    {"b.png": (second, conflicting)},
                )

            self.assertEqual(manifest.read_bytes(), original_manifest)

    def test_removed_associated_photo_does_not_transfer_legacy_record(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "a.png"
            original.touch()
            (folder / "a.json").write_text("{}", encoding="utf-8")
            resolve_photo_paths(folder, original.name)

            other = folder / "a.jpg"
            other.touch()
            original.unlink()
            registry = ImageRecordRegistry(folder)
            _, ambiguous = registry.resolve_all(
                [other.name],
                index=PhotoIndex.from_names([other.name]),
            )
            self.assertEqual(ambiguous, {other.name})

    def test_directory_index_tracks_collisions_in_one_precomputed_lookup(self):
        names = ["a.png", "a.JPG", "b.final.webp", "A.jpeg"]
        index = PhotoIndex.from_names(names)

        self.assertEqual(index.matching_stem("a.png"), ("a.png", "a.JPG", "A.jpeg"))
        self.assertEqual(index.matching_stem("b.final.webp"), ("b.final.webp",))
        self.assertEqual(index.names, tuple(names))

    def test_review_status_uses_exact_record_names(self):
        reviewed = ["wound10.json", "WOUND2.final.PNG.json"]

        self.assertFalse(is_record_reviewed("wound1.json", reviewed))
        self.assertTrue(is_record_reviewed("wound10.json", reviewed))
        self.assertTrue(is_record_reviewed("wound2.final.png.json", reviewed))

    def test_viewport_fit_preserves_image_aspect_ratio_with_letterboxing(self):
        source = Image.new("RGB", (400, 300), (240, 20, 10))

        canvas, transform = fit_image_to_viewport(source)

        self.assertEqual(canvas.size, (1280, 720))
        self.assertEqual(transform.image_size, (400, 300))
        self.assertEqual(canvas.getpixel((100, 360)), (0, 0, 0))
        self.assertEqual(canvas.getpixel((200, 360)), (240, 20, 10))
        self.assertEqual(canvas.getpixel((1200, 360)), (0, 0, 0))

    def test_viewport_fit_accepts_alternate_viewport_dimensions(self):
        source = Image.new("RGB", (300, 600), (20, 240, 10))

        canvas, transform = fit_image_to_viewport(source, (800, 600))

        self.assertEqual(canvas.size, (800, 600))
        self.assertEqual(transform.viewport_size, (800, 600))
        self.assertEqual(canvas.getpixel((200, 300)), (0, 0, 0))
        self.assertEqual(canvas.getpixel((400, 300)), (20, 240, 10))

    def test_thumbnail_loader_returns_detached_bounded_rgb_image(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "large.png"
            Image.new("RGB", (2400, 1200), (25, 50, 75)).save(path)

            thumbnail = load_thumbnail(path)

            self.assertLessEqual(thumbnail.width, 200)
            self.assertLessEqual(thumbnail.height, 150)
            self.assertEqual(thumbnail.mode, "RGB")
            self.assertEqual(thumbnail.getpixel((0, 0)), (25, 50, 75))

    def test_thumbnail_loader_rejects_bad_size_and_corrupted_image(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.png"
            path.write_bytes(b"not an image")

            with self.assertRaises(ValueError):
                load_thumbnail(path, (0, 10))
            with self.assertRaises(OSError):
                load_thumbnail(path)


if __name__ == "__main__":
    unittest.main()
