"""Estado tipado do fluxo de revisão BioVision."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from services.image_service import PhotoPaths

ROI_STAGES = {"background", "ferida", "necrotico", "infetado", "sao"}


class OperationStatus(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(slots=True)
class ApplicationState:
    """Fonte de verdade para identidade ativa e estado das operações clínicas."""

    selected_photo_name: str = ""
    photo_paths: PhotoPaths | None = None
    active_record_path: Path | None = None
    active_mask_path: Path | None = None
    record_revision: str | None = None
    active_specialist_id: str | None = None
    active_roi_category: str = "background"
    roi_points: dict[str, list[int | float]] = field(
        default_factory=lambda: {category: [] for category in ROI_STAGES}
    )
    unsaved_changes: bool = False
    audit_pending: bool = False
    loading_status: OperationStatus = OperationStatus.IDLE
    transaction_status: OperationStatus = OperationStatus.IDLE
    backup_restoration_status: OperationStatus = OperationStatus.IDLE
    last_error: str | None = None
    transition_history: list[str] = field(default_factory=list)

    def select_photo(self, photo: PhotoPaths, revision: str | None) -> None:
        self.photo_paths = photo
        self.selected_photo_name = photo.image.name
        self.active_record_path = photo.record
        self.active_mask_path = photo.mask
        self.record_revision = revision
        self.active_roi_category = "background"
        self.unsaved_changes = False
        self.last_error = None
        self.transition_history.append("photo_selected")

    def set_record_path(self, path: Path | None) -> None:
        self.active_record_path = path
        if path is None:
            self.photo_paths = None
            self.active_mask_path = None
            self.record_revision = None

    def set_mask_path(self, path: Path | None) -> None:
        self.active_mask_path = path

    def set_revision(self, revision: str | None) -> None:
        self.record_revision = revision

    def set_selected_photo_name(self, name: str) -> None:
        self.selected_photo_name = name

    def set_roi_category(self, category: str) -> None:
        if category not in ROI_STAGES:
            raise ValueError(f"Categoria ROI desconhecida: {category}.")
        self.active_roi_category = category
        self.transition_history.append(f"roi:{category}")

    def mark_dirty(self) -> None:
        self.unsaved_changes = True

    def begin_transaction(self) -> None:
        if self.transaction_status == OperationStatus.RUNNING:
            raise RuntimeError("Já existe uma gravação em curso.")
        self.transaction_status = OperationStatus.RUNNING
        self.audit_pending = False
        self.last_error = None
        self.transition_history.append("transaction_started")

    def finish_transaction(self, *, success: bool, revision: str | None = None) -> None:
        self.transaction_status = OperationStatus.SUCCEEDED if success else OperationStatus.FAILED
        if success:
            self.record_revision = revision
            self.unsaved_changes = False
            self.last_error = None
            self.transition_history.append("transaction_committed")
        else:
            self.transition_history.append("transaction_failed")

    def set_error(self, message: str) -> None:
        self.last_error = message
