"""Geração determinística das cinco máscaras ROI do BioVision."""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from services.clinical_validation import ROI_JSON_KEYS, validate_roi_points

MASK_COLORS = {
    "background": (0, 0, 255),
    "wound": (255, 0, 0),
    "necrotic": (0, 255, 0),
    "infected": (127, 0, 255),
    "healthy": (85, 85, 85),
}
MASK_BACKGROUND = (0, 0, 0)
VALID_MASK_COLORS = {MASK_BACKGROUND, *MASK_COLORS.values()}


def _has_only_colors(image: Image.Image, palette: set[tuple[int, int, int]]) -> bool:
    histogram = image.getcolors(maxcolors=len(palette))
    return histogram is not None and all(color in palette for _, color in histogram)


def create_mask(
    category: str,
    points: Sequence[int | float],
    size: tuple[int, int] = (1280, 720),
) -> np.ndarray:
    """Gera uma máscara RGB de dimensões (altura, largura), sem distorção."""
    if category not in ROI_JSON_KEYS:
        raise ValueError(f"Categoria ROI desconhecida: {category}.")
    validated = validate_roi_points(points, category)
    width, height = size
    if width <= 0 or height <= 0:
        raise ValueError("As dimensões da máscara têm de ser positivas.")
    mask = np.zeros((height, width, 3), dtype=np.uint8)
    if not validated:
        return mask

    vertices = np.asarray(validated, dtype=np.float64).reshape((-1, 2))
    if not np.isfinite(vertices).all():
        raise ValueError(f"A ROI {category} contém coordenadas inválidas.")
    polygon = np.rint(vertices).astype(np.int32).reshape((-1, 1, 2))
    cv2.fillPoly(mask, [polygon], MASK_COLORS[category])
    return mask


def resize_mask(
    mask: np.ndarray,
    size: tuple[int, int] = (640, 480),
) -> np.ndarray:
    """Redimensiona uma máscara categórica sem interpolar cores."""
    width, height = size
    if width <= 0 or height <= 0:
        raise ValueError("As dimensões da máscara têm de ser positivas.")
    if mask.ndim != 3 or mask.shape[2] != 3 or mask.dtype != np.uint8 or mask.size == 0:
        raise ValueError("A máscara tem de ser uma imagem RGB uint8 válida.")

    source = Image.fromarray(mask)
    if not _has_only_colors(source, VALID_MASK_COLORS):
        raise ValueError("A máscara contém cores de categoria não reconhecidas.")

    resized = source.resize((width, height), resample=Image.Resampling.NEAREST)
    if not _has_only_colors(resized, VALID_MASK_COLORS):
        raise ValueError("O redimensionamento gerou cores de máscara inválidas.")
    return np.asarray(resized)


def combine_masks(masks: Mapping[str, np.ndarray]) -> np.ndarray:
    """Combina categorias na ordem histórica, preservando a prioridade ROI."""
    categories = ("background", "wound", "necrotic", "infected", "healthy")
    if "background" not in masks:
        raise ValueError("A máscara de background é obrigatória.")
    background = masks["background"]
    if background.ndim != 3 or background.shape[2] != 3 or background.dtype != np.uint8:
        raise ValueError("A máscara de background tem dimensões inválidas.")
    if not _has_only_colors(
        Image.fromarray(background), {MASK_BACKGROUND, MASK_COLORS["background"]}
    ):
        raise ValueError("A máscara de background contém cores inválidas.")

    combined = background.copy()
    for category in categories[1:]:
        category_mask = masks.get(category)
        if category_mask is None:
            continue
        if category_mask.shape != background.shape or category_mask.dtype != np.uint8:
            raise ValueError("As dimensões das máscaras ROI não coincidem.")
        if not _has_only_colors(
            Image.fromarray(category_mask), {MASK_BACKGROUND, MASK_COLORS[category]}
        ):
            raise ValueError(f"A máscara {category} contém cores inválidas.")
        pixels = (category_mask != 0).any(axis=2)
        combined[pixels] = category_mask[pixels]

    if not _has_only_colors(Image.fromarray(combined), VALID_MASK_COLORS):
        raise ValueError("A composição contém cores ROI não reconhecidas.")
    return combined


def validate_mask_file(
    path: str | Path,
    size: tuple[int, int] = (640, 480),
) -> None:
    """Confirma que uma máscara PNG só contém cores ROI definidas."""
    try:
        with Image.open(path) as source:
            _validate_mask_image(source, size)
    except (OSError, ValueError) as exc:
        raise ValueError("A máscara exportada não é uma imagem válida.") from exc


def validate_mask_bytes(
    content: bytes,
    size: tuple[int, int] = (640, 480),
) -> None:
    """Valida uma máscara PNG em memória antes de a persistir."""
    try:
        with Image.open(io.BytesIO(content)) as source:
            _validate_mask_image(source, size)
    except (OSError, ValueError) as exc:
        raise ValueError("A máscara exportada não é uma imagem válida.") from exc


def _validate_mask_image(image: Image.Image, size: tuple[int, int]) -> None:
    if image.format != "PNG":
        raise ValueError("A máscara exportada tem de estar em formato PNG.")
    if image.size != size:
        raise ValueError("A máscara exportada tem dimensões incompatíveis.")
    histogram = image.convert("RGB").getcolors(maxcolors=len(VALID_MASK_COLORS) + 1)
    if histogram is None:
        raise ValueError("A máscara contém demasiadas cores distintas.")
    colors = {color for _, color in histogram}
    if not colors.issubset(VALID_MASK_COLORS):
        raise ValueError("A máscara contém cores de categoria não reconhecidas.")
