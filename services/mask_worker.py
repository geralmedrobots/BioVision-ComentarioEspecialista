"""Geração concorrente de máscaras a partir de snapshots imutáveis."""

from __future__ import annotations

import io
import logging
import queue
import threading
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from dataclasses import dataclass

from PIL import Image

from services.mask_service import (
    combine_masks,
    create_mask,
    resize_mask,
    validate_mask_bytes,
)

MASK_CATEGORIES = ("background", "wound", "necrotic", "infected", "healthy")
LOGGER = logging.getLogger(__name__)


class MaskGenerationCancelled(Exception):
    """A geração foi cancelada antes de produzir uma máscara utilizável."""


@dataclass(frozen=True, slots=True)
class MaskGenerationSnapshot:
    """Dados ROI congelados e revisão a que pertence uma máscara."""

    revision: str | None
    annotations: tuple[tuple[str, tuple[int | float, ...]], ...]
    image_size: tuple[int, int] = (1280, 720)
    export_size: tuple[int, int] = (640, 480)

    @classmethod
    def from_annotations(
        cls,
        revision: str | None,
        annotations: Mapping[str, Sequence[int | float]],
        *,
        image_size: tuple[int, int] = (1280, 720),
        export_size: tuple[int, int] = (640, 480),
    ) -> MaskGenerationSnapshot:
        unknown = set(annotations).difference(MASK_CATEGORIES)
        if unknown:
            raise ValueError("O snapshot contém categorias ROI desconhecidas.")
        frozen = tuple(
            (category, tuple(annotations.get(category, ()))) for category in MASK_CATEGORIES
        )
        return cls(revision, frozen, image_size, export_size)


@dataclass(frozen=True, slots=True)
class MaskGenerationResult:
    job_id: str
    revision: str | None
    content: bytes | None
    error: Exception | None


def generate_mask_png(
    snapshot: MaskGenerationSnapshot,
    cancelled: threading.Event | None = None,
) -> bytes:
    """Gera e valida a máscara exportada sem aceder a widgets Tk."""
    annotations = dict(snapshot.annotations)
    masks = {}
    for category in MASK_CATEGORIES:
        _check_cancelled(cancelled)
        masks[category] = create_mask(
            category,
            annotations.get(category, ()),
            snapshot.image_size,
        )
    _check_cancelled(cancelled)
    combined = combine_masks(masks)
    _check_cancelled(cancelled)
    resized = resize_mask(combined, snapshot.export_size)
    _check_cancelled(cancelled)
    buffer = io.BytesIO()
    Image.fromarray(resized).save(buffer, format="PNG")
    content = buffer.getvalue()
    _check_cancelled(cancelled)
    validate_mask_bytes(content, snapshot.export_size)
    return content


def _check_cancelled(cancelled: threading.Event | None) -> None:
    if cancelled is not None and cancelled.is_set():
        raise MaskGenerationCancelled("A geração de máscara foi cancelada.")


class MaskGenerationWorker:
    """Executa um único trabalho ROI e publica resultados numa fila thread-safe."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="biovision-mask",
        )
        self._results: queue.Queue[MaskGenerationResult] = queue.Queue()
        self._lock = threading.Lock()
        self._pending: dict[str, Future[bytes]] = {}
        self._cancellations: dict[str, threading.Event] = {}
        self._active_job: str | None = None
        self._closed = False

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._active_job is not None

    def submit(self, snapshot: MaskGenerationSnapshot) -> str:
        with self._lock:
            if self._closed:
                raise RuntimeError("O gerador de máscaras foi encerrado.")
            if self._active_job is not None:
                raise RuntimeError("Já existe uma geração de máscara em curso.")
            job_id = uuid.uuid4().hex
            cancelled = threading.Event()
            future = self._executor.submit(generate_mask_png, snapshot, cancelled)
            self._pending[job_id] = future
            self._cancellations[job_id] = cancelled
            self._active_job = job_id

            def publish(completed: Future[bytes]) -> None:
                self._publish(job_id, snapshot.revision, cancelled, completed)

            future.add_done_callback(publish)
            return job_id

    def poll(self) -> list[MaskGenerationResult]:
        """Retira resultados concluídos; invocar no thread proprietário da UI."""
        ready: list[MaskGenerationResult] = []
        while True:
            try:
                result = self._results.get_nowait()
            except queue.Empty:
                break
            with self._lock:
                self._pending.pop(result.job_id, None)
                cancellation = self._cancellations.pop(result.job_id, None)
                if self._active_job == result.job_id:
                    self._active_job = None
            if cancellation is not None and cancellation.is_set():
                result = MaskGenerationResult(
                    result.job_id,
                    result.revision,
                    None,
                    MaskGenerationCancelled("A geração de máscara foi cancelada."),
                )
            ready.append(result)
        return ready

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            future = self._pending.get(job_id)
            cancellation = self._cancellations.get(job_id)
            if future is None or cancellation is None:
                return False
            cancellation.set()
        future.cancel()
        return True

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            futures = tuple(self._pending.values())
            cancellations = tuple(self._cancellations.values())
        for cancellation in cancellations:
            cancellation.set()
        for future in futures:
            future.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _publish(
        self,
        job_id: str,
        revision: str | None,
        cancelled: threading.Event,
        future: Future[bytes],
    ) -> None:
        try:
            content = future.result()
        except (CancelledError, MaskGenerationCancelled) as error:
            result = MaskGenerationResult(job_id, revision, None, error)
        except Exception as error:
            LOGGER.exception("Mask generation failed", extra={"job_id": job_id})
            result = MaskGenerationResult(job_id, revision, None, error)
        else:
            if cancelled.is_set():
                result = MaskGenerationResult(
                    job_id,
                    revision,
                    None,
                    MaskGenerationCancelled("A geração de máscara foi cancelada."),
                )
            else:
                result = MaskGenerationResult(job_id, revision, content, None)
        self._results.put(result)
