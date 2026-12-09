"""Operações geométricas para edição de polígonos ROI."""

from __future__ import annotations

from math import hypot

ANNOTATION_SIZE = (1280.0, 720.0)


def _validate_point(point: tuple[float, float]) -> None:
    x, y = point
    if not (0 <= x < ANNOTATION_SIZE[0] and 0 <= y < ANNOTATION_SIZE[1]):
        raise ValueError("O ponto tem de estar dentro da imagem.")


def _point_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> tuple[float, tuple[float, float]]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        projection = start
    else:
        ratio = max(
            0.0,
            min(
                1.0,
                ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared,
            ),
        )
        projection = (start[0] + ratio * dx, start[1] + ratio * dy)
    return hypot(point[0] - projection[0], point[1] - projection[1]), projection


def _orientation(
    first: tuple[float, float],
    second: tuple[float, float],
    third: tuple[float, float],
) -> float:
    return (second[0] - first[0]) * (third[1] - first[1]) - (second[1] - first[1]) * (
        third[0] - first[0]
    )


def _segments_intersect(
    first_start: tuple[float, float],
    first_end: tuple[float, float],
    second_start: tuple[float, float],
    second_end: tuple[float, float],
) -> bool:
    epsilon = 1e-9
    first_a = _orientation(first_start, first_end, second_start)
    first_b = _orientation(first_start, first_end, second_end)
    second_a = _orientation(second_start, second_end, first_start)
    second_b = _orientation(second_start, second_end, first_end)

    def on_segment(
        start: tuple[float, float],
        point: tuple[float, float],
        end: tuple[float, float],
    ) -> bool:
        return (
            min(start[0], end[0]) - epsilon <= point[0] <= max(start[0], end[0]) + epsilon
            and min(start[1], end[1]) - epsilon <= point[1] <= max(start[1], end[1]) + epsilon
        )

    if abs(first_a) <= epsilon and on_segment(first_start, second_start, first_end):
        return True
    if abs(first_b) <= epsilon and on_segment(first_start, second_end, first_end):
        return True
    if abs(second_a) <= epsilon and on_segment(second_start, first_start, second_end):
        return True
    if abs(second_b) <= epsilon and on_segment(second_start, first_end, second_end):
        return True
    return first_a * first_b < 0 and second_a * second_b < 0


def _validate_simple_polygon(
    points: list[int | float],
    changed_edges: set[int] | None = None,
) -> None:
    vertices = list(zip(points[::2], points[1::2]))
    if len(set(vertices)) < 3:
        raise ValueError("O polígono tem de manter pelo menos três vértices distintos.")

    area = sum(
        vertices[index][0] * vertices[(index + 1) % len(vertices)][1]
        - vertices[(index + 1) % len(vertices)][0] * vertices[index][1]
        for index in range(len(vertices))
    )
    if abs(area) <= 1e-9:
        raise ValueError("A edição produziria um polígono sem área.")

    count = len(vertices)
    candidates = range(count) if changed_edges is None else changed_edges
    checked: set[tuple[int, int]] = set()
    for first in candidates:
        first_next = (first + 1) % count
        for second in range(count):
            pair = (min(first, second), max(first, second))
            if pair in checked:
                continue
            checked.add(pair)
            second_next = (second + 1) % count
            if first == second or first_next == second or second_next == first:
                continue
            if vertices[first] == vertices[first_next] or vertices[second] == vertices[second_next]:
                continue
            if _segments_intersect(
                vertices[first],
                vertices[first_next],
                vertices[second],
                vertices[second_next],
            ):
                raise ValueError("A edição produziria um polígono com auto-interseção.")


def nearest_vertex(
    points: list[int | float],
    point: tuple[float, float],
    tolerance: float = 16.0,
) -> int | None:
    """Returns the nearest vertex index when it falls within the tolerance."""
    _validate_point(point)
    if len(points) < 6 or len(points) % 2:
        return None
    candidates = (
        (hypot(points[index] - point[0], points[index + 1] - point[1]), index // 2)
        for index in range(0, len(points), 2)
    )
    distance, index = min(candidates)
    return index if distance <= tolerance else None


def move_vertex(
    points: list[int | float],
    index: int,
    point: tuple[float, float],
) -> list[int | float]:
    """Moves one vertex while preserving the legacy flat coordinate format."""
    _validate_point(point)
    if len(points) < 6 or len(points) % 2 or not 0 <= index < len(points) // 2:
        raise ValueError("O polígono ou o vértice selecionado é inválido.")
    updated = list(points)
    updated[index * 2 : index * 2 + 2] = point
    vertex_count = len(points) // 2
    _validate_simple_polygon(updated, {(index - 1) % vertex_count, index})
    return updated


def insert_vertex(
    points: list[int | float],
    point: tuple[float, float],
    tolerance: float = 24.0,
) -> list[int | float]:
    """Inserts a vertex at the nearest polygon edge within the tolerance."""
    _validate_point(point)
    if len(points) < 6 or len(points) % 2:
        raise ValueError("É necessário um polígono válido com pelo menos três vértices.")
    vertices = list(zip(points[::2], points[1::2]))
    edges = [
        _point_segment_distance(point, vertices[index], vertices[(index + 1) % len(vertices)])
        for index in range(len(vertices))
    ]
    edge_index = min(range(len(edges)), key=lambda index: edges[index][0])
    distance, projection = edges[edge_index]
    if distance > tolerance:
        raise ValueError("Clique junto a uma aresta do polígono para inserir um vértice.")
    insertion_index = (edge_index + 1) * 2
    updated = list(points)
    updated[insertion_index:insertion_index] = projection
    _validate_simple_polygon(updated, {edge_index, edge_index + 1})
    return updated


def delete_vertex(points: list[int | float], index: int) -> list[int | float]:
    """Deletes a vertex only when at least three vertices remain."""
    if len(points) < 8 or len(points) % 2 or not 0 <= index < len(points) // 2:
        raise ValueError("O polígono tem de manter pelo menos três vértices.")
    updated = list(points)
    del updated[index * 2 : index * 2 + 2]
    _validate_simple_polygon(updated, {(index - 1) % (len(updated) // 2)})
    return updated
