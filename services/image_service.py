"""Descoberta das fotografias disponíveis para anotação."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict

from PIL import Image, ImageOps

from security.auth_service import AuthenticatedSession, AuthService, Permission
from services.coordinate_service import ImageTransform
from services.json_repository import JsonRepository

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


class AmbiguousImageRecordError(ValueError):
    """Um registo legado não pode ser associado a uma única imagem."""


class ImageAssociationError(OSError):
    """O índice persistente de associações de imagem está inválido ou inacessível."""


class ImageIdentityConflictError(AmbiguousImageRecordError):
    """A fotografia já não corresponde à identidade persistente do registo."""


class PreviousImageAssociation(TypedDict):
    image_name: str
    image_id: str
    record: str
    mask: str
    file_identity: str
    identity_version: NotRequired[int]
    content_sha256: NotRequired[str]


class ImageAssociation(TypedDict):
    image_name: str
    image_id: str
    record: str
    mask: str
    file_identity: str
    identity_version: NotRequired[int]
    content_sha256: NotRequired[str]
    previous_associations: NotRequired[list[PreviousImageAssociation]]


@dataclass(frozen=True)
class PhotoPaths:
    """Caminhos determinísticos da imagem, do registo e da máscara exportada."""

    image: Path
    record: Path
    mask: Path
    has_stem_collision: bool
    image_id: str
    content_sha256: str
    file_identity: str


def _association_snapshot(entry: ImageAssociation) -> PreviousImageAssociation:
    snapshot: PreviousImageAssociation = {
        "image_name": entry["image_name"],
        "image_id": entry["image_id"],
        "record": entry["record"],
        "mask": entry["mask"],
        "file_identity": entry["file_identity"],
    }
    if "identity_version" in entry:
        snapshot["identity_version"] = entry["identity_version"]
    if "content_sha256" in entry:
        snapshot["content_sha256"] = entry["content_sha256"]
    return snapshot


def _validate_content_sha256(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ImageAssociationError("O fingerprint da fotografia é inválido.")
    return value


def _image_fingerprint(path: Path) -> tuple[str, str]:
    """Obtém identidade estável e hash, rejeitando alterações durante a leitura."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as image_file:
            before = os.fstat(image_file.fileno())
            for chunk in iter(lambda: image_file.read(1024 * 1024), b""):
                digest.update(chunk)
            after = os.fstat(image_file.fileno())
        current = path.stat()
    except OSError as exc:
        raise ImageIdentityConflictError(
            "Não foi possível verificar a fotografia original."
        ) from exc

    identity = f"{before.st_dev}:{before.st_ino}"
    if (
        identity != f"{after.st_dev}:{after.st_ino}"
        or identity != f"{current.st_dev}:{current.st_ino}"
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_size != current.st_size
        or before.st_mtime_ns != current.st_mtime_ns
    ):
        raise ImageIdentityConflictError(
            "A fotografia foi alterada durante a verificação da identidade."
        )
    return identity, digest.hexdigest()


def _validate_previous_associations(value: object) -> list[PreviousImageAssociation]:
    if not isinstance(value, list) or len(value) > 10:
        raise ImageAssociationError("O histórico de reassociações é inválido.")
    validated: list[PreviousImageAssociation] = []
    for previous in value:
        if not isinstance(previous, dict):
            raise ImageAssociationError("O histórico de reassociações é inválido.")
        image_name = previous.get("image_name")
        image_id = previous.get("image_id")
        record_name = previous.get("record")
        mask_name = previous.get("mask")
        file_identity = previous.get("file_identity")
        if not isinstance(image_name, str):
            raise ImageAssociationError("O histórico de reassociações é inválido.")
        if not isinstance(image_id, str):
            raise ImageAssociationError("O histórico de reassociações é inválido.")
        if not isinstance(record_name, str):
            raise ImageAssociationError("O histórico de reassociações é inválido.")
        if not isinstance(mask_name, str):
            raise ImageAssociationError("O histórico de reassociações é inválido.")
        if not isinstance(file_identity, str):
            raise ImageAssociationError("O histórico de reassociações é inválido.")
        identity_version = previous.get("identity_version", 1)
        if type(identity_version) is not int or identity_version not in (1, 2):
            raise ImageAssociationError("O histórico contém uma versão de identidade inválida.")
        if identity_version == 2:
            content_sha256 = _validate_content_sha256(previous.get("content_sha256"))
        if (
            Path(image_name).name != image_name
            or Path(image_name).suffix.lower() not in IMAGE_EXTENSIONS
            or Path(record_name).name != record_name
            or Path(mask_name).name != mask_name
            or not record_name.lower().endswith(".json")
            or not mask_name.lower().endswith("_mixed_roi.png")
        ):
            raise ImageAssociationError("O histórico contém caminhos inválidos.")
        try:
            uuid.UUID(image_id)
        except ValueError as exc:
            raise ImageAssociationError("O histórico contém um identificador inválido.") from exc
        snapshot: PreviousImageAssociation = {
            "image_name": image_name,
            "image_id": image_id,
            "record": record_name,
            "mask": mask_name,
            "file_identity": file_identity,
        }
        if identity_version == 2:
            snapshot["identity_version"] = identity_version
            snapshot["content_sha256"] = content_sha256
        validated.append(snapshot)
    return validated


@dataclass(frozen=True)
class PhotoIndex:
    """Índice imutável das fotografias de uma leitura da pasta."""

    names: tuple[str, ...]
    names_by_stem: dict[str, tuple[str, ...]]

    @classmethod
    def from_names(cls, names: Sequence[str]) -> PhotoIndex:
        grouped: dict[str, list[str]] = defaultdict(list)
        normalized_names = tuple(names)
        for name in normalized_names:
            grouped[Path(name).stem.casefold()].append(name)
        return cls(
            normalized_names,
            {stem: tuple(matches) for stem, matches in grouped.items()},
        )

    @classmethod
    def from_directory(cls, directory: str | Path) -> PhotoIndex:
        return cls.from_names(list_photos(directory))

    def matching_stem(self, image_name: str) -> tuple[str, ...]:
        return self.names_by_stem.get(Path(image_name).stem.casefold(), ())


class ImageRecordRegistry:
    """Associa identificadores locais persistentes às imagens e saídas clínicas."""

    MANIFEST_NAME = ".biovision-image-associations.json"

    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.manifest_path = self.directory / self.MANIFEST_NAME
        self._associations: dict[str, ImageAssociation] = self._load()
        self.conflicts: dict[str, AmbiguousImageRecordError] = {}

    def _load(self) -> dict[str, ImageAssociation]:
        try:
            with JsonRepository._exclusive_lock(self.manifest_path):
                if not self.manifest_path.exists():
                    return {}
                data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ImageAssociationError(
                "Não foi possível ler o índice de associações das fotografias."
            ) from exc
        return self._validate(data)

    @staticmethod
    def _validate(data: object) -> dict[str, ImageAssociation]:
        if not isinstance(data, dict) or data.get("version") not in (1, 2):
            raise ImageAssociationError("O índice de associações tem um formato inválido.")
        associations = data.get("associations")
        if not isinstance(associations, dict):
            raise ImageAssociationError("O índice de associações tem um formato inválido.")
        validated: dict[str, ImageAssociation] = {}
        claimed_records: set[str] = set()
        for key, value in associations.items():
            if (
                not isinstance(key, str)
                or not isinstance(value, dict)
                or not isinstance(value.get("image_name"), str)
                or value["image_name"].casefold() != key
                or not isinstance(value.get("image_id"), str)
                or not isinstance(value.get("record"), str)
                or not isinstance(value.get("mask"), str)
                or not isinstance(value.get("file_identity"), str)
            ):
                raise ImageAssociationError("O índice de associações contém uma entrada inválida.")
            identity_version = value.get("identity_version", 1)
            if type(identity_version) is not int or identity_version not in (1, 2):
                raise ImageAssociationError("O índice contém uma versão de identidade inválida.")
            if identity_version == 2:
                content_sha256 = _validate_content_sha256(value.get("content_sha256"))
            previous_associations = _validate_previous_associations(
                value.get("previous_associations", [])
            )
            image_name = value["image_name"]
            try:
                uuid.UUID(value["image_id"])
            except ValueError as exc:
                raise ImageAssociationError(
                    "O índice contém um identificador de fotografia inválido."
                ) from exc
            record_name = value["record"]
            mask_name = value["mask"]
            if (
                Path(image_name).name != image_name
                or Path(image_name).suffix.lower() not in IMAGE_EXTENSIONS
                or Path(record_name).name != record_name
                or Path(mask_name).name != mask_name
                or not record_name.lower().endswith(".json")
                or not mask_name.lower().endswith("_mixed_roi.png")
                or record_name.casefold() in claimed_records
            ):
                raise ImageAssociationError("O índice contém caminhos ou identidades duplicadas.")
            claimed_records.add(record_name.casefold())
            entry: ImageAssociation = {
                "image_name": image_name,
                "image_id": value["image_id"],
                "record": record_name,
                "mask": mask_name,
                "file_identity": value["file_identity"],
            }
            if identity_version == 2:
                entry["identity_version"] = identity_version
                entry["content_sha256"] = content_sha256
            if previous_associations:
                entry["previous_associations"] = previous_associations
            validated[key] = entry
        return validated

    def _save(
        self,
        additions: dict[str, ImageAssociation],
        removals: dict[str, ImageAssociation],
        replacements: dict[str, tuple[ImageAssociation, ImageAssociation]] | None = None,
    ) -> None:
        replacements = replacements or {}
        if not additions and not removals and not replacements:
            return
        temporary_path: Path | None = None
        try:
            with JsonRepository._exclusive_lock(self.manifest_path):
                latest = self._load_unlocked()
                for key, expected in removals.items():
                    if latest.get(key) != expected:
                        raise ImageAssociationError(
                            "A associação da fotografia mudou noutra instância."
                        )
                    del latest[key]
                for key, (expected, replacement) in replacements.items():
                    if latest.get(key) != expected:
                        raise ImageAssociationError(
                            "A associação da fotografia mudou noutra instância."
                        )
                    latest[key] = replacement
                for key, value in additions.items():
                    existing = latest.get(key)
                    if existing is not None and existing != value:
                        raise ImageAssociationError(
                            "A associação da fotografia mudou noutra instância."
                        )
                    latest[key] = value
                latest = self._validate({"version": 2, "associations": latest})
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self.directory,
                    prefix=f".{self.MANIFEST_NAME}.",
                    suffix=".tmp",
                    delete=False,
                ) as temporary:
                    temporary_path = Path(temporary.name)
                    json.dump(
                        {"version": 2, "associations": latest},
                        temporary,
                        ensure_ascii=False,
                        indent=2,
                    )
                    temporary.write("\n")
                    temporary.flush()
                    os.fsync(temporary.fileno())
                os.replace(temporary_path, self.manifest_path)
                self._associations = latest
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            if isinstance(exc, ImageAssociationError):
                raise
            raise ImageAssociationError(
                "Não foi possível guardar a associação da fotografia."
            ) from exc

    def reassociate_photo(
        self,
        photo_name: str,
        *,
        action: str,
        confirmed: bool,
        auth_service: AuthService,
        session: AuthenticatedSession,
    ) -> PhotoPaths:
        """Resolve a same-name identity conflict only after explicit user confirmation."""
        auth_service.require(session, Permission.REASSOCIATE_IMAGES)
        if not confirmed:
            raise ImageIdentityConflictError(
                "A reassociação exige confirmação explícita do especialista."
            )
        if action not in {"existing_record", "new_record"}:
            raise ValueError("A ação de reassociação não é reconhecida.")
        image = self.directory / photo_name
        if not image.is_file() or image.suffix.lower() not in IMAGE_EXTENSIONS:
            raise FileNotFoundError("A fotografia selecionada já não está disponível.")
        file_identity, content_sha256 = _image_fingerprint(image)
        key = image.name.casefold()
        self._associations = self._load()
        entry = self._associations.get(key)
        if entry is None:
            raise ImageIdentityConflictError(
                "Não existe uma associação histórica inequívoca para esta fotografia."
            )
        identity_version = entry.get("identity_version", 1)
        if (
            entry["image_name"] != image.name
            or (
                identity_version == 2
                and entry["file_identity"] == file_identity
                and entry["content_sha256"] == content_sha256
            )
            or (
                identity_version == 1
                and self._matches_legacy_identity(
                    entry["file_identity"],
                    image,
                    require_ctime=True,
                )
            )
        ):
            raise ImageIdentityConflictError(
                "O conflito da fotografia mudou. Atualize a galeria antes de continuar."
            )

        if action == "existing_record":
            record_name = entry["record"]
            mask_name = entry["mask"]
            updated: ImageAssociation = {
                **entry,
                "identity_version": 2,
                "file_identity": file_identity,
                "content_sha256": content_sha256,
            }
        else:
            occupied_records = {
                association["record"].casefold()
                for association_key, association in self._associations.items()
                if association_key != key
            }
            occupied_masks = {
                association["mask"].casefold()
                for association_key, association in self._associations.items()
                if association_key != key
            }
            base = image.stem
            record_name = f"{base}.json"
            mask_name = f"{base}_mixed_roi.png"
            if (
                record_name.casefold() == entry["record"].casefold()
                or record_name.casefold() in occupied_records
                or mask_name.casefold() in occupied_masks
                or (self.directory / record_name).exists()
                or (self.directory / mask_name).exists()
            ):
                while True:
                    unique = uuid.uuid4().hex
                    base = f"{image.name}.{unique}"
                    record_name = f"{base}.json"
                    mask_name = f"{base}_mixed_roi.png"
                    if (
                        record_name.casefold() not in occupied_records
                        and mask_name.casefold() not in occupied_masks
                        and not (self.directory / record_name).exists()
                        and not (self.directory / mask_name).exists()
                    ):
                        break
            updated = {
                "image_name": image.name,
                "image_id": uuid.uuid4().hex,
                "record": record_name,
                "mask": mask_name,
                "identity_version": 2,
                "file_identity": file_identity,
                "content_sha256": content_sha256,
            }
        previous = _association_snapshot(entry)
        history = [*entry.get("previous_associations", []), previous]
        updated["previous_associations"] = history[-10:]

        self._save({}, {}, {key: (entry, updated)})
        try:
            self.verify_photo(
                PhotoPaths(
                    image,
                    self.directory / record_name,
                    self.directory / mask_name,
                    len(PhotoIndex.from_directory(self.directory).matching_stem(image.name)) > 1,
                    updated["image_id"],
                    content_sha256,
                    file_identity,
                )
            )
        except ImageIdentityConflictError:
            self._save({}, {}, {key: (updated, entry)})
            raise

        return PhotoPaths(
            image,
            self.directory / record_name,
            self.directory / mask_name,
            len(PhotoIndex.from_directory(self.directory).matching_stem(image.name)) > 1,
            updated["image_id"],
            content_sha256,
            file_identity,
        )

    def restore_previous_association(
        self,
        photo_name: str,
        *,
        confirmed: bool,
        auth_service: AuthService,
        session: AuthenticatedSession,
    ) -> PhotoPaths:
        """Restores the last association snapshot without changing clinical files."""
        auth_service.require(session, Permission.REASSOCIATE_IMAGES)
        if not confirmed:
            raise ImageIdentityConflictError(
                "A restauração da associação exige confirmação explícita."
            )
        self._associations = self._load()
        key = photo_name.casefold()
        entry = self._associations.get(key)
        history = entry.get("previous_associations", []) if entry else []
        if entry is None or entry["image_name"] != photo_name or not history:
            raise ImageIdentityConflictError(
                "Não existe uma associação anterior que possa ser restaurada."
            )
        image = self.directory / photo_name
        file_identity, content_sha256 = _image_fingerprint(image)
        if (
            entry.get("identity_version") != 2
            or entry["file_identity"] != file_identity
            or entry["content_sha256"] != content_sha256
        ):
            raise ImageIdentityConflictError(
                "A fotografia foi alterada desde a última reassociação. "
                "Atualize a galeria antes de restaurar."
            )

        previous = history[-1]
        restored: ImageAssociation = {
            "image_name": previous["image_name"],
            "image_id": previous["image_id"],
            "record": previous["record"],
            "mask": previous["mask"],
            "file_identity": previous["file_identity"],
        }
        previous_version = previous.get("identity_version", 1)
        if previous_version == 2:
            restored["identity_version"] = previous_version
            restored["content_sha256"] = previous["content_sha256"]
        remaining_history = history[:-1]
        if remaining_history:
            restored["previous_associations"] = remaining_history
        self._save({}, {}, {key: (entry, restored)})
        return PhotoPaths(
            image,
            self.directory / restored["record"],
            self.directory / restored["mask"],
            len(PhotoIndex.from_directory(self.directory).matching_stem(image.name)) > 1,
            restored["image_id"],
            content_sha256,
            file_identity,
        )

    def conflict_details(self, photo_name: str) -> dict[str, str | bool] | None:
        """Returns non-clinical association details for an explicit conflict prompt."""
        self._associations = self._load()
        entry = self._associations.get(photo_name.casefold())
        if entry is None or entry["image_name"] != photo_name:
            return None
        return {
            "image_name": entry["image_name"],
            "image_id": entry["image_id"],
            "record_name": entry["record"],
            "mask_name": entry["mask"],
            "record_exists": (self.directory / entry["record"]).is_file(),
            "mask_exists": (self.directory / entry["mask"]).is_file(),
        }

    def has_previous_association(self, photo_name: str) -> bool:
        """Reports whether a prior explicit mapping can be restored."""
        self._associations = self._load()
        entry = self._associations.get(photo_name.casefold())
        return bool(
            entry and entry["image_name"] == photo_name and entry.get("previous_associations")
        )

    def _load_unlocked(self) -> dict[str, ImageAssociation]:
        if not self.manifest_path.exists():
            return {}
        return self._validate(json.loads(self.manifest_path.read_text(encoding="utf-8")))

    def resolve_all(
        self,
        photo_names: Sequence[str],
        *,
        index: PhotoIndex | None = None,
    ) -> tuple[dict[str, PhotoPaths], set[str]]:
        """Resolve uma galeria e persiste todas as novas associações numa escrita."""
        photo_index = index or PhotoIndex.from_names(photo_names)
        self._associations = self._load()
        self.conflicts = {}
        claimed = {entry["record"].casefold(): key for key, entry in self._associations.items()}
        present_keys = {name.casefold() for name in photo_index.names}
        name_counts: dict[str, int] = defaultdict(int)
        for name in photo_index.names:
            name_counts[name.casefold()] += 1
        resolved: dict[str, PhotoPaths] = {}
        ambiguous: set[str] = set()
        additions: dict[str, ImageAssociation] = {}
        removals: dict[str, ImageAssociation] = {}
        for photo_name in photo_names:
            try:
                resolved[photo_name] = self._resolve_one(
                    photo_name,
                    photo_index,
                    claimed,
                    additions,
                    removals,
                    present_keys,
                    name_counts,
                )
            except AmbiguousImageRecordError as error:
                ambiguous.add(photo_name)
                self.conflicts[photo_name] = error
        self._save(additions, removals)
        return resolved, ambiguous

    def verify_photo(self, photo: PhotoPaths) -> None:
        """Confirma que a fotografia aberta ainda pertence ao mesmo registo."""
        self._associations = self._load()
        entry = next(
            (
                association
                for association in self._associations.values()
                if association["image_id"] == photo.image_id
            ),
            None,
        )
        if entry is None or entry["record"] != photo.record.name:
            raise ImageIdentityConflictError(
                "A associação desta fotografia mudou. Reabra a imagem antes de guardar."
            )
        identity, fingerprint = _image_fingerprint(photo.image)
        if (
            identity != photo.file_identity
            or fingerprint != photo.content_sha256
            or entry.get("identity_version") != 2
            or entry.get("file_identity") != identity
            or entry.get("content_sha256") != fingerprint
        ):
            raise ImageIdentityConflictError(
                "A fotografia foi substituída ou alterada desde que o registo foi aberto. "
                "As alterações clínicas não foram guardadas."
            )

    def _resolve_one(
        self,
        photo_name: str,
        index: PhotoIndex,
        claimed: dict[str, str],
        additions: dict[str, ImageAssociation],
        removals: dict[str, ImageAssociation],
        present_keys: set[str],
        name_counts: dict[str, int],
    ) -> PhotoPaths:
        image = self.directory / photo_name
        if not image.is_file() or image.suffix.lower() not in IMAGE_EXTENSIONS:
            raise FileNotFoundError("A fotografia selecionada já não está disponível.")
        file_identity, content_sha256 = _image_fingerprint(image)
        key = image.name.casefold()
        if name_counts[key] > 1:
            raise AmbiguousImageRecordError(
                "Existem fotografias que só diferem entre maiúsculas e minúsculas."
            )
        entry = additions.get(key) or self._associations.get(key)
        if entry is not None:
            if entry["image_name"] != image.name:
                if entry["image_name"].casefold() != image.name.casefold():
                    raise AmbiguousImageRecordError(
                        "A fotografia foi renomeada; valide manualmente a associação clínica."
                    )
            if entry.get("identity_version") == 2:
                if (
                    entry["file_identity"] != file_identity
                    or entry["content_sha256"] != content_sha256
                ):
                    raise ImageIdentityConflictError(
                        "A fotografia foi substituída ou alterada, mas existe um registo "
                        "clínico associado ao nome anterior. Não edite este registo."
                    )
            elif not self._matches_legacy_identity(
                entry["file_identity"],
                image,
                require_ctime=entry["image_name"] == image.name,
            ):
                raise ImageIdentityConflictError(
                    "A associação criada por uma versão anterior não pode ser verificada "
                    "com segurança. O registo está preservado e requer reassociação explícita."
                )
            updated_entry: ImageAssociation = {
                **entry,
                "image_name": image.name,
                "identity_version": 2,
                "file_identity": file_identity,
                "content_sha256": content_sha256,
            }
            if updated_entry != entry:
                additions[key] = updated_entry
                if entry.get("image_name") != image.name:
                    removals[key] = entry
            entry = updated_entry
            record = self.directory / entry["record"]
            mask = self.directory / entry["mask"]
            return PhotoPaths(
                image,
                record,
                mask,
                len(index.matching_stem(image.name)) > 1,
                entry["image_id"],
                content_sha256,
                file_identity,
            )

        renamed = [
            (old_key, old_entry)
            for old_key, old_entry in self._associations.items()
            if old_key not in present_keys
            and old_key not in removals
            and self._matches_rename_identity(old_entry, image, file_identity, content_sha256)
        ]
        if len(renamed) > 1:
            raise AmbiguousImageRecordError(
                "A fotografia corresponde a mais de uma associação histórica."
            )
        if renamed:
            old_key, old_entry = renamed[0]
            renamed_entry: ImageAssociation = {
                **old_entry,
                "image_name": image.name,
                "identity_version": 2,
                "file_identity": file_identity,
                "content_sha256": content_sha256,
            }
            additions[key] = renamed_entry
            removals[old_key] = old_entry
            claimed[renamed_entry["record"].casefold()] = key
            record = self.directory / renamed_entry["record"]
            mask = self.directory / renamed_entry["mask"]
            return PhotoPaths(
                image,
                record,
                mask,
                len(index.matching_stem(image.name)) > 1,
                renamed_entry["image_id"],
                content_sha256,
                file_identity,
            )

        collisions = index.matching_stem(image.name)
        has_collision = len(collisions) > 1
        legacy_record = self.directory / f"{image.stem}.json"
        image_record = self.directory / f"{image.name}.json"
        image_mask = self.directory / f"{image.name}_mixed_roi.png"
        owner = claimed.get(legacy_record.name.casefold())

        if image_record.exists():
            record, mask = image_record, image_mask
        elif has_collision and legacy_record.exists() and owner is None:
            raise AmbiguousImageRecordError(
                "Existe um registo legado associado apenas ao nome base, que corresponde "
                "a várias fotografias. O registo não foi associado automaticamente."
            )
        elif owner is not None and owner != key:
            if has_collision:
                record, mask = image_record, image_mask
            else:
                raise AmbiguousImageRecordError(
                    "O registo legado está associado a outra fotografia e não foi reutilizado."
                )
        elif has_collision:
            record, mask = image_record, image_mask
        else:
            record = legacy_record
            mask = self.directory / f"{image.stem}_mixed_roi.png"

        new_entry: ImageAssociation = {
            "image_name": image.name,
            "image_id": uuid.uuid4().hex,
            "record": record.name,
            "mask": mask.name,
            "identity_version": 2,
            "file_identity": file_identity,
            "content_sha256": content_sha256,
        }
        additions[key] = new_entry
        claimed[record.name.casefold()] = key
        return PhotoPaths(
            image,
            record,
            mask,
            has_collision,
            new_entry["image_id"],
            content_sha256,
            file_identity,
        )

    @staticmethod
    def _matches_legacy_identity(
        identity: str,
        image: Path,
        *,
        require_ctime: bool = False,
    ) -> bool:
        try:
            (
                recorded_device,
                recorded_inode,
                recorded_size,
                recorded_mtime,
                recorded_ctime,
            ) = identity.split(":")
            stat_result = image.stat()
        except (OSError, ValueError):
            return False
        matches = (
            recorded_device == str(stat_result.st_dev)
            and recorded_inode == str(stat_result.st_ino)
            and recorded_size == str(stat_result.st_size)
            and recorded_mtime == str(stat_result.st_mtime_ns)
        )
        return matches and (not require_ctime or recorded_ctime == str(stat_result.st_ctime_ns))

    @classmethod
    def _matches_rename_identity(
        cls,
        entry: ImageAssociation,
        image: Path,
        file_identity: str,
        content_sha256: str,
    ) -> bool:
        if entry.get("identity_version") == 2:
            return (
                entry.get("file_identity") == file_identity
                and entry.get("content_sha256") == content_sha256
            )
        return cls._matches_legacy_identity(entry["file_identity"], image)


def fit_image_to_viewport(
    image: Image.Image,
    viewport_size: tuple[int, int] = (1280, 720),
) -> tuple[Image.Image, ImageTransform]:
    """Fits an image without distortion and returns its original-to-view mapping."""
    transform = ImageTransform(image.size, viewport_size)
    return render_image_to_viewport(image, transform), transform


def render_image_to_viewport(image: Image.Image, transform: ImageTransform) -> Image.Image:
    """Renders an image for a transform with cropping, zoom and pan as needed."""
    if image.size != transform.image_size:
        raise ValueError("A imagem e a transformação têm dimensões incompatíveis.")
    viewport_size = transform.viewport_size
    image_width, image_height = transform.image_size
    rendered_width = max(1, round(image_width * transform.scale))
    rendered_height = max(1, round(image_height * transform.scale))
    canvas = Image.new("RGB", viewport_size, (0, 0, 0))
    origin_x, origin_y = map(round, transform.origin)
    left = max(0, origin_x)
    top = max(0, origin_y)
    right = min(viewport_size[0], origin_x + rendered_width)
    bottom = min(viewport_size[1], origin_y + rendered_height)
    if right <= left or bottom <= top:
        return canvas
    scale_x = image_width / rendered_width
    scale_y = image_height / rendered_height
    source_box = (
        (left - origin_x) * scale_x,
        (top - origin_y) * scale_y,
        min(image_width, (right - origin_x) * scale_x),
        min(image_height, (bottom - origin_y) * scale_y),
    )
    source = image if image.mode == "RGB" else image.convert("RGB")
    rendered = source.resize((right - left, bottom - top), Image.Resampling.LANCZOS, box=source_box)
    canvas.paste(rendered, (left, top))
    return canvas


def load_thumbnail(
    image_path: str | Path,
    size: tuple[int, int] = (200, 150),
) -> Image.Image:
    """Loads a detached, bounded-size RGB thumbnail suitable for a worker thread."""
    if min(size) <= 0:
        raise ValueError("As dimensões da miniatura têm de ser positivas.")
    with Image.open(image_path) as source:
        thumbnail = ImageOps.exif_transpose(source).convert("RGB")
        thumbnail.thumbnail(size, Image.Resampling.LANCZOS)
        thumbnail.load()
        return thumbnail


def list_photos(directory: str | Path) -> list[str]:
    """Lista fotografias suportadas, incluindo imagens sem registo JSON."""
    folder = Path(directory)
    return sorted(
        (
            path.name
            for path in folder.iterdir()
            if path.is_file()
            and path.suffix.lower() in IMAGE_EXTENSIONS
            and not path.name.lower().endswith("_mixed_roi.png")
        ),
        key=str.casefold,
    )


def resolve_photo_paths(
    directory: str | Path,
    photo_name: str,
    *,
    photos: Sequence[str] | PhotoIndex | None = None,
    registry: ImageRecordRegistry | None = None,
) -> PhotoPaths:
    """Resolve a saída persistente, preservando compatibilidade com JSON legado."""
    folder = Path(directory)
    photo_index = (
        photos
        if isinstance(photos, PhotoIndex)
        else PhotoIndex.from_names(photos if photos is not None else list_photos(folder))
    )
    image_registry = registry or ImageRecordRegistry(folder)
    resolved, ambiguous = image_registry.resolve_all([photo_name], index=photo_index)
    if photo_name in ambiguous:
        raise image_registry.conflicts[photo_name]
    return resolved[photo_name]


def is_record_reviewed(record_name: str, reviewed_records: Collection[str]) -> bool:
    """Compara nomes de registo completos, nunca fragmentos de texto."""
    expected = record_name.casefold()
    return any(record.casefold() == expected for record in reviewed_records)
