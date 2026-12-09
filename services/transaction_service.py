"""Commit coordenado de vários ficheiros locais com recuperação."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path

from services.json_repository import JsonRepository, JsonRepositoryError
from services.mask_service import validate_mask_file


class FileTransactionError(OSError):
    """Falha na gravação coordenada de ficheiros."""


class FileTransactionCommittedError(FileTransactionError):
    """As saídas foram gravadas, mas ficaram artefactos para recuperação."""


def transaction_journal_path(record_path: str | Path) -> Path:
    """Devolve o caminho estável do journal associado a um registo."""
    record = Path(record_path)
    return record.with_suffix(record.suffix + ".biovision-txn.json")


AUDIT_OUTBOX_SUFFIX = ".biovision-audit-pending.json"


def audit_outbox_path(record: Path) -> Path:
    return record.with_name(record.name + AUDIT_OUTBOX_SUFFIX)


def _write_journal(path: Path, payload: dict) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = Path(file.name)
            json.dump(payload, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_path, path)
    except (OSError, TypeError, ValueError) as exc:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise FileTransactionError("Não foi possível preparar a transação.") from exc


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_transaction_output(path: Path, target: Path | None = None) -> None:
    output = target or path
    if output.name.lower().endswith((".json", ".json.bak")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FileTransactionError("Um registo JSON temporário é inválido.") from exc
        if not isinstance(data, dict):
            raise FileTransactionError("O registo JSON tem de conter um objeto.")
    elif output.suffix.lower() == ".png":
        try:
            validate_mask_file(path)
        except ValueError as exc:
            raise FileTransactionError("A máscara temporária é inválida.") from exc
    else:
        raise FileTransactionError("O tipo de ficheiro da transação não é suportado.")


def _validator_for(
    target: Path,
    validators: Mapping[Path, Callable[[Path], None]],
) -> Callable[[Path], None]:
    custom_validator = validators.get(target)
    if custom_validator is not None:
        return custom_validator
    return lambda staged_path: _validate_transaction_output(staged_path, target)


def _cleanup(entries: list[dict], journal: Path) -> None:
    for entry in entries:
        for key in ("stage", "backup"):
            name = entry.get(key)
            if name is not None:
                Path(name).unlink(missing_ok=True)
    journal.unlink(missing_ok=True)


def _rollback(entries: list[dict]) -> None:
    for entry in entries:
        if not entry.get("existed"):
            continue
        backup_name = entry.get("backup")
        if not isinstance(backup_name, str):
            raise FileTransactionError("Falta a cópia anterior para rollback.")
        backup = Path(backup_name)
        if not backup.is_file():
            raise FileTransactionError("A cópia anterior não está disponível.")
        expected_digest = entry.get("backup_sha256")
        if expected_digest is not None and _digest(backup) != expected_digest:
            raise FileTransactionError("A cópia anterior está danificada.")

    for entry in reversed(entries):
        target = Path(entry["target"])
        backup_name = entry.get("backup")
        if entry.get("existed"):
            backup = Path(backup_name)
            with tempfile.NamedTemporaryFile(
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".rollback.tmp",
                delete=False,
            ) as temporary:
                rollback_path = Path(temporary.name)
            shutil.copyfile(backup, rollback_path)
            os.replace(rollback_path, target)
        elif target.is_file() and _digest(target) == entry["sha256"]:
            target.unlink()


def _validate_entries(journal: Path, entries: list[dict]) -> None:
    parent = journal.parent.resolve()
    journal_suffix = ".biovision-txn.json"
    if not journal.name.endswith(journal_suffix):
        raise FileTransactionError("O journal de gravação tem um nome inválido.")
    record_name = journal.name[: -len(journal_suffix)]
    if not record_name.lower().endswith(".json"):
        raise FileTransactionError("O journal não corresponde a um registo JSON.")
    mask_name = record_name[: -len(".json")] + "_mixed_roi.png"
    allowed_targets = {
        record_name,
        record_name + ".bak",
        record_name + AUDIT_OUTBOX_SUFFIX,
        mask_name,
    }
    seen_targets = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise FileTransactionError("O journal de gravação é inválido.")
        target_name = entry.get("target")
        if not isinstance(target_name, str) or Path(target_name).name not in allowed_targets:
            raise FileTransactionError("O journal aponta para uma saída inesperada.")
        target_filename = Path(target_name).name
        if target_filename in seen_targets:
            raise FileTransactionError("O journal contém saídas duplicadas.")
        seen_targets.add(target_filename)
        for key in ("target", "stage", "backup"):
            name = entry.get(key)
            if name is None and key == "backup":
                continue
            if not isinstance(name, str):
                raise FileTransactionError("O journal de gravação é inválido.")
            path = Path(name)
            if path.parent.resolve() != parent:
                raise FileTransactionError(
                    "O journal contém um caminho fora da pasta da transação."
                )
            if key == "stage" and (
                not path.name.startswith(f".{target_filename}.") or not path.name.endswith(".stage")
            ):
                raise FileTransactionError("O caminho temporário do journal é inválido.")
            if key == "backup" and (
                not path.name.startswith(f".{target_filename}.")
                or not path.name.endswith(".backup")
            ):
                raise FileTransactionError("A cópia de segurança do journal é inválida.")
        digest = entry.get("sha256")
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise FileTransactionError("O journal de gravação é inválido.")
        if not isinstance(entry.get("existed"), bool) or (
            entry["existed"] != (entry.get("backup") is not None)
        ):
            raise FileTransactionError("O estado anterior do journal é inválido.")
        backup_digest = entry.get("backup_sha256")
        if "backup_sha256" in entry:
            if entry["existed"] and (
                not isinstance(backup_digest, str)
                or len(backup_digest) != 64
                or any(character not in "0123456789abcdef" for character in backup_digest)
            ):
                raise FileTransactionError("O fingerprint da cópia anterior é inválido.")
            if not entry["existed"] and backup_digest is not None:
                raise FileTransactionError("O journal contém um fingerprint sem cópia anterior.")
        # Older journals omit backup_sha256 for both existing and new targets.
    if record_name not in seen_targets or mask_name not in seen_targets:
        raise FileTransactionError("O journal não contém JSON e máscara.")


def recover_transaction(
    journal_path: str | Path,
    validators: Mapping[Path, Callable[[Path], None]] | None = None,
) -> None:
    """Conclui uma transação interrompida ou restaura todos os ficheiros."""
    journal = Path(journal_path)
    journal_suffix = ".biovision-txn.json"
    if not journal.name.endswith(journal_suffix):
        raise FileTransactionError("O journal de gravação tem um nome inválido.")
    record_name = journal.name[: -len(journal_suffix)]
    if not record_name.lower().endswith(".json"):
        raise FileTransactionError("O journal não corresponde a um registo JSON.")
    record = journal.with_name(record_name)
    mask = journal.with_name(record_name[: -len(".json")] + "_mixed_roi.png")
    backup = journal.with_name(record_name + ".bak")
    lock_targets = sorted((record, mask, backup, audit_outbox_path(record)), key=str)

    with ExitStack() as locks:
        for target in lock_targets:
            locks.enter_context(JsonRepository._exclusive_lock(target))
        if not journal.exists():
            return

        payload: dict = {}
        entries: list[dict] = []
        validated = False
        try:
            payload = json.loads(journal.read_text(encoding="utf-8"))
            entries = payload["entries"]
            if payload.get("version") != 1 or not isinstance(entries, list) or not entries:
                raise ValueError("invalid journal structure")
            _validate_entries(journal, entries)
            if any(Path(entry["target"]) not in lock_targets for entry in entries):
                raise FileTransactionError("O journal contém um alvo sem bloqueio.")
            validated = True
            validator_map = validators or {}
            for entry in entries:
                target = Path(entry["target"])
                stage = Path(entry["stage"])
                validator = _validator_for(target, validator_map)
                if stage.exists():
                    if _digest(stage) != entry["sha256"]:
                        raise FileTransactionError("Um ficheiro temporário está danificado.")
                    if validator is not None:
                        validator(stage)
                    os.replace(stage, target)
                elif not target.is_file() or _digest(target) != entry["sha256"]:
                    raise FileTransactionError(
                        "A transação não pode ser concluída com ficheiros íntegros."
                    )
                if validator is not None:
                    validator(target)
            _cleanup(entries, journal)
        except FileTransactionError:
            if not validated:
                raise
            try:
                _rollback(entries)
                _cleanup(entries, journal)
            except (OSError, KeyError, TypeError) as rollback_error:
                raise FileTransactionError(
                    "A recuperação falhou; os ficheiros de segurança e o journal "
                    "foram preservados para recuperação manual."
                ) from rollback_error
            raise
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            if validated:
                try:
                    _rollback(entries)
                    _cleanup(entries, journal)
                except (OSError, KeyError, TypeError) as rollback_error:
                    raise FileTransactionError(
                        "A recuperação falhou; os ficheiros de segurança e o journal "
                        "foram preservados para recuperação manual."
                    ) from rollback_error
            raise FileTransactionError(
                "A recuperação foi interrompida; nenhum dado foi confirmado como guardado."
            ) from exc


def commit_files(
    journal_path: str | Path,
    outputs: Mapping[Path, bytes],
    *,
    expected_fingerprints: Mapping[Path, str | None] | None = None,
    validators: Mapping[Path, Callable[[Path], None]] | None = None,
    lock_paths: Sequence[Path] = (),
    pre_commit_check: Callable[[], None] | None = None,
    post_commit_check: Callable[[], None] | None = None,
) -> None:
    """Grava saídas relacionadas com journal, bloqueios e rollback recuperável."""
    journal = Path(journal_path)
    if not outputs:
        raise ValueError("A transação tem de conter pelo menos um ficheiro.")
    targets = [Path(path) for path in outputs]
    parent = journal.parent.resolve()
    additional_locks = [Path(path) for path in lock_paths]
    if journal in targets or any(
        path.parent.resolve() != parent for path in (*targets, *additional_locks)
    ):
        raise ValueError("Todos os ficheiros da transação têm de partilhar a pasta.")

    entries = []
    created_artifacts: list[Path] = []
    validator_map = validators or {}
    with ExitStack() as locks:
        for target in sorted(set(targets + additional_locks), key=str):
            locks.enter_context(JsonRepository._exclusive_lock(target))
        if journal.exists():
            raise FileTransactionError(
                "Existe uma transação pendente; recupere-a antes de guardar."
            )
        try:
            if pre_commit_check is not None:
                pre_commit_check()
            for target, content in zip(targets, outputs.values(), strict=True):
                expected = (expected_fingerprints or {}).get(target, ...)
                if expected is not ... and JsonRepository.fingerprint(target) != expected:
                    raise FileTransactionError(
                        "O registo foi alterado desde que foi aberto. "
                        "Reabra-o e reveja as alterações."
                    )
                transaction_id = uuid.uuid4().hex
                stage = target.with_name(f".{target.name}.{transaction_id}.stage")
                created_artifacts.append(stage)
                backup = (
                    target.with_name(f".{target.name}.{transaction_id}.backup")
                    if target.is_file()
                    else None
                )
                descriptor = os.open(stage, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(descriptor, "wb") as file:
                    file.write(content)
                    file.flush()
                    os.fsync(file.fileno())
                if backup is not None:
                    descriptor = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    created_artifacts.append(backup)
                    with os.fdopen(descriptor, "wb") as file, target.open("rb") as previous:
                        shutil.copyfileobj(previous, file)
                        file.flush()
                        os.fsync(file.fileno())
                entries.append(
                    {
                        "target": str(target),
                        "stage": str(stage),
                        "backup": str(backup) if backup is not None else None,
                        "backup_sha256": _digest(backup) if backup is not None else None,
                        "sha256": _digest(stage),
                        "existed": backup is not None,
                    }
                )
                validator = _validator_for(target, validator_map)
                validator(stage)

            payload = {"version": 1, "entries": entries}
            _write_journal(journal, payload)
            for entry in entries:
                stage = Path(str(entry["stage"]))
                target = Path(str(entry["target"]))
                os.replace(stage, target)
                validator = _validator_for(target, validator_map)
                validator(target)
            if post_commit_check is not None:
                post_commit_check()
        except (OSError, TypeError, ValueError, JsonRepositoryError) as exc:
            if entries:
                try:
                    _rollback(entries)
                    _cleanup(entries, journal)
                except (OSError, KeyError, TypeError) as rollback_error:
                    raise FileTransactionError(
                        "A gravação falhou e o rollback necessita de recuperação. "
                        "O journal foi preservado."
                    ) from rollback_error
            for artifact in created_artifacts:
                artifact.unlink(missing_ok=True)
            raise FileTransactionError(
                "Não foi possível guardar todas as saídas da anotação."
            ) from exc
        try:
            _cleanup(entries, journal)
        except OSError as cleanup_error:
            raise FileTransactionCommittedError(
                "Os dados foram guardados e validados, mas a limpeza da transação "
                "ficou pendente. A aplicação tentará concluí-la na próxima abertura."
            ) from cleanup_error
