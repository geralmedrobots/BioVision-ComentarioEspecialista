"""Transformações reversíveis entre imagem clínica e viewport."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ImageTransform:
    """Escala com preservação de aspeto, letterboxing, zoom e deslocamento."""

    image_size: tuple[int, int]
    viewport_size: tuple[int, int]
    zoom: float = 1.0
    pan: tuple[float, float] = (0.0, 0.0)

    def __post_init__(self) -> None:
        image_width, image_height = self.image_size
        view_width, view_height = self.viewport_size
        if min(image_width, image_height, view_width, view_height) <= 0:
            raise ValueError("As dimensões da imagem e do viewport têm de ser positivas.")
        if self.zoom <= 0:
            raise ValueError("O fator de zoom tem de ser positivo.")

    @property
    def scale(self) -> float:
        image_width, image_height = self.image_size
        view_width, view_height = self.viewport_size
        return min(view_width / image_width, view_height / image_height) * self.zoom

    @property
    def origin(self) -> tuple[float, float]:
        image_width, image_height = self.image_size
        view_width, view_height = self.viewport_size
        rendered_width = image_width * self.scale
        rendered_height = image_height * self.scale
        return (
            (view_width - rendered_width) / 2 + self.pan[0],
            (view_height - rendered_height) / 2 + self.pan[1],
        )

    def image_to_viewport(self, point: tuple[float, float]) -> tuple[float, float]:
        """Converte coordenadas da imagem original para o viewport."""
        origin_x, origin_y = self.origin
        return (
            origin_x + point[0] * self.scale,
            origin_y + point[1] * self.scale,
        )

    def viewport_to_image(
        self,
        point: tuple[float, float],
        *,
        clamp: bool = False,
    ) -> tuple[float, float] | None:
        """Converte rato/toque para pixels originais; ignora letterbox por defeito."""
        origin_x, origin_y = self.origin
        image_width, image_height = self.image_size
        x = (point[0] - origin_x) / self.scale
        y = (point[1] - origin_y) / self.scale
        if clamp:
            return (
                min(max(x, 0.0), float(image_width)),
                min(max(y, 0.0), float(image_height)),
            )
        if 0 <= x < image_width and 0 <= y < image_height:
            return x, y
        return None

    def image_to_mask(
        self,
        point: tuple[float, float],
        mask_size: tuple[int, int],
    ) -> tuple[float, float]:
        """Converte coordenadas da imagem original para a máscara exportada."""
        mask_width, mask_height = mask_size
        image_width, image_height = self.image_size
        if min(mask_width, mask_height) <= 0:
            raise ValueError("As dimensões da máscara têm de ser positivas.")
        return (
            point[0] * mask_width / image_width,
            point[1] * mask_height / image_height,
        )

    def mask_to_image(
        self,
        point: tuple[float, float],
        mask_size: tuple[int, int],
    ) -> tuple[float, float]:
        """Converte coordenadas da máscara para pixels originais."""
        mask_width, mask_height = mask_size
        if min(mask_width, mask_height) <= 0:
            raise ValueError("As dimensões da máscara têm de ser positivas.")
        image_width, image_height = self.image_size
        return (
            point[0] * image_width / mask_width,
            point[1] * image_height / mask_height,
        )

    def annotation_to_viewport(
        self,
        point: tuple[float, float],
        annotation_size: tuple[int, int] = (1280, 720),
    ) -> tuple[float, float]:
        """Map legacy normalized annotation coordinates to the aspect-fit viewport."""
        annotation_width, annotation_height = annotation_size
        if min(annotation_width, annotation_height) <= 0:
            raise ValueError("As dimensões das coordenadas ROI têm de ser positivas.")
        image_width, image_height = self.image_size
        image_point = (
            point[0] * image_width / annotation_width,
            point[1] * image_height / annotation_height,
        )
        return self.image_to_viewport(image_point)

    def viewport_to_annotation(
        self,
        point: tuple[float, float],
        annotation_size: tuple[int, int] = (1280, 720),
    ) -> tuple[float, float] | None:
        """Map pointer input to the legacy normalized ROI coordinate convention."""
        annotation_width, annotation_height = annotation_size
        if min(annotation_width, annotation_height) <= 0:
            raise ValueError("As dimensões das coordenadas ROI têm de ser positivas.")
        image_point = self.viewport_to_image(point)
        if image_point is None:
            return None
        image_width, image_height = self.image_size
        return (
            image_point[0] * annotation_width / image_width,
            image_point[1] * annotation_height / image_height,
        )
