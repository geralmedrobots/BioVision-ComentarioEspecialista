"""Dados da submissão em processamento pelo worker de máscaras."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PendingMaskSubmission:
    job_id: str
    clinical_data: dict[str, object]
    roi_data: dict[str, list]
    form_snapshot: tuple
    photo_id: str
    record_path: Path
    revision: str | None
