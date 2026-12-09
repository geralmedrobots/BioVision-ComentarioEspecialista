"""Mede operações locais com imagens e históricos integralmente sintéticos."""

import hashlib
import json
import platform
import shutil
import statistics
import tempfile
import time
import uuid
from pathlib import Path

IMPORT_STARTED = time.perf_counter()


def _measure(operation, repetitions=5):
    elapsed, cpu = [], []
    for _ in range(repetitions):
        cpu_started = time.process_time()
        start = time.perf_counter()
        operation()
        elapsed.append(1000 * (time.perf_counter() - start))
        cpu.append(1000 * (time.process_time() - cpu_started))
    return {
        "mediana_ms": round(statistics.median(elapsed), 3),
        "cpu_mediana_ms": round(statistics.median(cpu), 3),
    }


def _seed_audit(path, event_count):
    previous = "0" * 64
    with path.open("wb") as target:
        for index in range(event_count):
            event = {
                "event_id": str(uuid.UUID(int=index + 1)),
                "specialist_id": "especialista-sintetico",
                "record_id": "amostra.json",
                "timestamp": "2026-12-04T10:00:00+00:00",
                "operation": "clinical_record_submitted",
                "previous_revision_id": None,
                "new_revision_id": "sintetica",
                "result": "success",
                "previous_hash": previous,
            }
            encoded = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
            previous = hashlib.sha256(encoded).hexdigest()
            event["event_hash"] = previous
            target.write(json.dumps(event, sort_keys=True, separators=(",", ":")).encode() + b"\n")


def main():
    import resource

    import cv2
    import numpy as np
    import PIL
    from PIL import Image

    import ComentarioEspecialista
    from services.audit_service import AuditService
    from services.coordinate_service import ImageTransform
    from services.image_service import (
        ImageRecordRegistry,
        PhotoIndex,
        list_photos,
        load_thumbnail,
        render_image_to_viewport,
    )
    from services.mask_worker import MaskGenerationSnapshot, generate_mask_png
    from services.transaction_service import commit_files, transaction_journal_path

    result = {
        "plataforma": platform.platform(),
        "python": platform.python_version(),
        "dependencias": {
            "Pillow": PIL.__version__,
            "OpenCV": cv2.__version__,
            "NumPy": np.__version__,
        },
        "importacao_ms": round(1000 * (time.perf_counter() - IMPORT_STARTED), 3),
        "versao": getattr(ComentarioEspecialista, "__version__", "base"),
        "colecoes": {},
        "auditoria": {},
    }
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        paths = base / "imagens"
        paths.mkdir()
        template = base / "sintetica.jpg"
        random = np.random.default_rng(42)
        image = Image.fromarray(random.integers(30, 200, (540, 960, 3), dtype=np.uint8))
        image.save(template, quality=80)
        result["jpeg_bytes"] = template.stat().st_size
        last_size = 0
        for size in (10, 100, 500, 1000, 5000):
            for index in range(last_size, size):
                shutil.copyfile(template, paths / f"imagem-{index:05}.jpg")
            last_size = size
            names = list_photos(paths)
            registry = ImageRecordRegistry(paths)
            result["colecoes"][size] = {
                "enumeracao_e_indice": _measure(lambda: PhotoIndex.from_names(list_photos(paths))),
                "primeira_associacao": _measure(lambda: registry.resolve_all(names), 1),
                "primeira_miniatura_descodificada": _measure(
                    lambda: load_thumbnail(paths / names[0])
                ),
            }
        asset = paths / names[0]

        def decode():
            with Image.open(asset) as source:
                return source.convert("RGB")

        result["abertura_jpeg"] = _measure(decode)
        result["viewport_4x"] = _measure(
            lambda: render_image_to_viewport(
                image, ImageTransform(image.size, (1920, 1080), zoom=4.0)
            )
        )
        snapshot = MaskGenerationSnapshot.from_annotations(
            None, {"wound": (140, 180, 680, 210, 510, 560)}
        )
        result["mascara_png"] = _measure(lambda: generate_mask_png(snapshot))
        mask_content = generate_mask_png(snapshot)
        record = base / "amostra.json"
        mask = base / "amostra_mixed_roi.png"
        result["transacao_json_png"] = _measure(
            lambda: commit_files(
                transaction_journal_path(record), {record: b'{"idade":42}', mask: mask_content}
            )
        )

        def record_event():
            audit.record_event(
                specialist_id="especialista-sintetico",
                record_id=record.name,
                operation="clinical_record_submitted",
                previous_revision_id=None,
                new_revision_id="sintetica",
                result="success",
            )

        for size in (100, 1000, 10000, 100000):
            path = base / f"audit-{size}.jsonl"
            _seed_audit(path, size)
            audit = AuditService(path)
            result["auditoria"][size] = {
                "verificacao_integral": _measure(audit.verify, 3),
                "acrescentar_apos_verificacao": _measure(record_event),
            }
    result["pico_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
