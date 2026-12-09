"""Interactive ROI tools shared with the main desktop window."""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from tkinter import messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

from security.auth_service import Role
from services.clinical_validation import ValidationError
from services.coordinate_service import ImageTransform
from services.image_service import render_image_to_viewport
from services.mask_service import create_mask as build_mask
from services.polygon_editor import delete_vertex, insert_vertex, move_vertex, nearest_vertex


class ROIEditorMixin:
    """Image display, pointer interaction, and ROI editing behavior."""

    image_transform: ImageTransform | None
    original_image: Image.Image | None
    roi_canvas: tk.Canvas
    window: tk.Tk
    vertex_edit_button: ttk.Button
    images_for_mixed_roi: dict[str, np.ndarray]
    _roi_undo: dict[str, list[list[int | float]]]
    _roi_redo: dict[str, list[list[int | float]]]
    _roi_edit_mode: bool
    _roi_insert_pending: bool
    _selected_roi_vertex: int | None
    _roi_edit_error: str | None
    _roi_stroke_snapshot: list[int | float] | None
    _pan_start: tuple[int, int, float, float] | None
    last_x: int | float | None
    last_y: int | float | None

    @property
    def current_stage(self) -> str:
        raise NotImplementedError

    def _is_read_only(self) -> bool:
        session = getattr(self, "auth_session", None)
        return session is not None and session.role is Role.REVIEWER

    def _draw_roi_outline(self, points: list[int | float]) -> None:
        if self.image_transform is None:
            return
        for index in range(0, len(points) - 2, 2):
            start = self.image_transform.annotation_to_viewport((points[index], points[index + 1]))
            end = self.image_transform.annotation_to_viewport(
                (points[index + 2], points[index + 3])
            )
            self.roi_canvas.create_line(
                *start,
                *end,
                fill="green",
                width=3,
                tags="line",
            )

    def _active_roi_points(self) -> list[int | float]:
        attributes = {
            "background": "roi_background",
            "ferida": "roi_ferida",
            "necrotico": "roi_necrotico",
            "infetado": "roi_infetado",
            "sao": "roi_sao",
        }
        attribute = attributes.get(getattr(self, "current_stage", ""))
        return getattr(self, attribute, []) if attribute else []

    def _render_roi_canvas(self) -> None:
        if self.image_transform is None or self.original_image is None:
            return
        self.image_roi = render_image_to_viewport(self.original_image, self.image_transform)
        self.image_tk = ImageTk.PhotoImage(self.image_roi)
        self.roi_canvas.delete("all")
        self.roi_canvas.create_image(0, 0, anchor="nw", image=self.image_tk)
        setattr(self.roi_canvas, "image", self.image_tk)
        points = self._active_roi_points()
        self._draw_roi_outline(points)
        if getattr(self, "_roi_edit_mode", False):
            for index in range(0, len(points), 2):
                x, y = self.image_transform.annotation_to_viewport(
                    (points[index], points[index + 1])
                )
                is_selected = index // 2 == self._selected_roi_vertex
                radius = 7 if is_selected else 5
                color = (
                    "#d93025"
                    if self._roi_edit_error and is_selected
                    else "#ffcc00"
                    if is_selected
                    else "#ffffff"
                )
                self.roi_canvas.create_oval(
                    x - radius,
                    y - radius,
                    x + radius,
                    y + radius,
                    fill=color,
                    outline="#17324d",
                    width=2,
                    tags="roi-vertex",
                )

    def _on_roi_canvas_resize(self, event) -> None:
        if self.image_transform is None or min(event.width, event.height) <= 1:
            return
        current = self.image_transform
        viewport_size = (event.width, event.height)
        if current.viewport_size == viewport_size:
            return
        old_width, old_height = current.viewport_size
        pan = (
            current.pan[0] * viewport_size[0] / old_width,
            current.pan[1] * viewport_size[1] / old_height,
        )
        self.image_transform = replace(
            current,
            viewport_size=viewport_size,
            pan=pan,
        )
        self._render_roi_canvas()

    def _zoom_roi(self, event=None, factor: float = 1.15) -> str:
        if self.image_transform is None:
            return "break"
        current = self.image_transform
        zoom = min(4.0, max(0.5, current.zoom * factor))
        if zoom == current.zoom:
            return "break"
        anchor = (
            getattr(event, "x", current.viewport_size[0] // 2),
            getattr(event, "y", current.viewport_size[1] // 2),
        )
        image_anchor = current.viewport_to_image(anchor, clamp=True)
        if image_anchor is None:
            return "break"
        next_transform = replace(current, zoom=zoom)
        base_x, base_y = replace(next_transform, pan=(0.0, 0.0)).origin
        scale = next_transform.scale
        pan = (
            anchor[0] - image_anchor[0] * scale - base_x,
            anchor[1] - image_anchor[1] * scale - base_y,
        )
        self.image_transform = replace(next_transform, pan=pan)
        self.last_x = self.last_y = None
        self._render_roi_canvas()
        return "break"

    def _zoom_roi_wheel(self, event) -> str:
        delta = getattr(event, "delta", 0)
        if getattr(event, "num", 0) == 4 or delta > 0:
            return self._zoom_roi(event, 1.15)
        if getattr(event, "num", 0) == 5 or delta < 0:
            return self._zoom_roi(event, 1 / 1.15)
        return "break"

    def _fit_roi_view(self, _event=None) -> str:
        if self.image_transform is not None:
            self.image_transform = replace(self.image_transform, zoom=1.0, pan=(0.0, 0.0))
            self.last_x = self.last_y = None
            self._render_roi_canvas()
        return "break"

    def _start_roi_pan(self, event) -> str:
        if self.image_transform is not None:
            self._pan_start = (
                event.x,
                event.y,
                self.image_transform.pan[0],
                self.image_transform.pan[1],
            )
        return "break"

    def _move_roi_pan(self, event) -> str:
        if self._pan_start is None or self.image_transform is None:
            return "break"
        start_x, start_y, pan_x, pan_y = self._pan_start
        self.image_transform = replace(
            self.image_transform,
            pan=(pan_x + event.x - start_x, pan_y + event.y - start_y),
        )
        self.last_x = self.last_y = None
        self._render_roi_canvas()
        return "break"

    def _end_roi_pan(self, _event) -> str:
        self._pan_start = None
        return "break"

    def _record_roi_undo(self, points: list[int | float]) -> None:
        category = getattr(self, "current_stage", "")
        self._roi_undo.setdefault(category, []).append(list(points))
        self._roi_redo.setdefault(category, []).clear()

    def _restore_roi_history(self, undo: bool) -> str:
        if self._is_read_only():
            return "break"
        category = getattr(self, "current_stage", "")
        source = self._roi_undo if undo else self._roi_redo
        destination = self._roi_redo if undo else self._roi_undo
        history = source.setdefault(category, [])
        if not history:
            return "break"
        points = self._active_roi_points()
        destination.setdefault(category, []).append(list(points))
        restored = history.pop()
        attributes = {
            "background": "roi_background",
            "ferida": "roi_ferida",
            "necrotico": "roi_necrotico",
            "infetado": "roi_infetado",
            "sao": "roi_sao",
        }
        setattr(self, attributes[category], restored)
        cache_keys = {
            "background": ("background", "background"),
            "ferida": ("wound", "ferida"),
            "necrotico": ("necrotic", "necrotico"),
            "infetado": ("infected", "infetado"),
            "sao": ("healthy", "sao"),
        }
        mask_category, cache_key = cache_keys[category]
        self.images_for_mixed_roi[cache_key] = (
            build_mask(mask_category, restored)
            if restored
            else np.zeros((720, 1280, 3), dtype=np.uint8)
        )
        self.last_x = self.last_y = None
        self._render_roi_canvas()
        return "break"

    def _undo_roi(self, _event=None) -> str:
        return self._restore_roi_history(undo=True)

    def _redo_roi(self, _event=None) -> str:
        return self._restore_roi_history(undo=False)

    def _toggle_roi_edit_mode(self) -> None:
        if self._is_read_only():
            return
        self._roi_edit_mode = not self._roi_edit_mode
        self._roi_insert_pending = False
        self._selected_roi_vertex = None
        self._roi_edit_error = None
        self.vertex_edit_button.configure(
            text="Concluir edição" if self._roi_edit_mode else "Editar vértices"
        )
        self._render_roi_canvas()

    def _request_vertex_insertion(self) -> None:
        if self._is_read_only():
            return
        if not self._roi_edit_mode:
            self._toggle_roi_edit_mode()
        self._roi_insert_pending = True
        self._selected_roi_vertex = None

    def _delete_selected_vertex(self) -> None:
        if self._is_read_only():
            return
        if self._selected_roi_vertex is None:
            messagebox.showinfo(
                "Editar região",
                "Selecione um vértice antes de o eliminar.",
                parent=self.window,
            )
            return
        before = self._active_roi_points()
        try:
            updated = delete_vertex(before, self._selected_roi_vertex)
        except ValueError as error:
            messagebox.showwarning("Região inválida", str(error), parent=self.window)
            return
        if not self._refresh_active_roi_mask(updated):
            return
        self._record_roi_undo(before)
        self._set_active_roi_points(updated)
        self._selected_roi_vertex = None
        self._render_roi_canvas()

    def _set_active_roi_points(self, points: list[int | float]) -> None:
        attributes = {
            "background": "roi_background",
            "ferida": "roi_ferida",
            "necrotico": "roi_necrotico",
            "infetado": "roi_infetado",
            "sao": "roi_sao",
        }
        attribute = attributes.get(self.current_stage)
        if attribute is None:
            raise ValueError(f"Categoria ROI desconhecida: {self.current_stage}")
        setattr(self, attribute, points)

    def _refresh_active_roi_mask(self, points: list[int | float]) -> bool:
        categories = {
            "background": ("background", "background"),
            "ferida": ("wound", "ferida"),
            "necrotico": ("necrotic", "necrotico"),
            "infetado": ("infected", "infetado"),
            "sao": ("healthy", "sao"),
        }
        category = categories.get(self.current_stage)
        if category is not None:
            try:
                mask = (
                    build_mask(category[0], points)
                    if points
                    else np.zeros((720, 1280, 3), dtype=np.uint8)
                )
            except ValidationError as error:
                messagebox.showwarning(
                    "Região inválida",
                    f"A edição não pode ser aplicada.\n{error}",
                    parent=self.window,
                )
                return False
            self.images_for_mixed_roi[category[1]] = mask
        return True

    def start_draw(self, event) -> None:
        if self._is_read_only():
            return
        if self.image_transform is None:
            return
        self.roi_canvas.focus_set()
        point = self.image_transform.viewport_to_annotation((event.x, event.y))
        if point is None:
            self.last_x = self.last_y = None
            return
        if self._roi_edit_mode:
            points = self._active_roi_points()
            if self._roi_insert_pending:
                try:
                    updated = insert_vertex(points, point)
                except ValueError as error:
                    messagebox.showwarning("Editar região", str(error), parent=self.window)
                    self._roi_insert_pending = False
                    return
                if not self._refresh_active_roi_mask(updated):
                    self._roi_insert_pending = False
                    return
                self._record_roi_undo(points)
                self._set_active_roi_points(updated)
                self._selected_roi_vertex = nearest_vertex(
                    updated,
                    point,
                    tolerance=float("inf"),
                )
                self._roi_insert_pending = False
                self._render_roi_canvas()
                return
            self._selected_roi_vertex = nearest_vertex(points, point)
            self._roi_edit_error = None
            self._roi_stroke_snapshot = (
                list(points) if self._selected_roi_vertex is not None else None
            )
            self._render_roi_canvas()
            return
        self.last_x, self.last_y = point
        self._roi_stroke_snapshot = list(self._active_roi_points())

    def _finish_roi_stroke(self, _event=None) -> None:
        before = self._roi_stroke_snapshot
        self._roi_stroke_snapshot = None
        edit_error = getattr(self, "_roi_edit_error", None)
        self._roi_edit_error = None
        if getattr(self, "_roi_edit_mode", False) and edit_error:
            messagebox.showwarning(
                "Vértice não movido",
                edit_error,
                parent=self.window,
            )
        if before is not None and before != self._active_roi_points():
            if getattr(self, "_roi_edit_mode", False) and not self._refresh_active_roi_mask(
                self._active_roi_points()
            ):
                self._set_active_roi_points(before)
                self._render_roi_canvas()
                return
            self._record_roi_undo(before)

    def draw(self, event, points: list[int | float]) -> None:
        if self._is_read_only():
            return
        if self.image_transform is None:
            return
        point = self.image_transform.viewport_to_annotation((event.x, event.y))
        if point is None:
            self.last_x = self.last_y = None
            return
        if self._roi_edit_mode:
            if self._selected_roi_vertex is None or self._roi_stroke_snapshot is None:
                return
            try:
                updated = move_vertex(
                    self._active_roi_points(),
                    self._selected_roi_vertex,
                    point,
                )
            except ValueError as error:
                self._roi_edit_error = str(error)
                self._render_roi_canvas()
                return
            self._set_active_roi_points(updated)
            self._render_roi_canvas()
            return
        x, y = point
        if self.last_x is None or self.last_y is None:
            self.last_x, self.last_y = x, y
            return
        start = self.image_transform.annotation_to_viewport((self.last_x, self.last_y))
        end = self.image_transform.annotation_to_viewport((x, y))
        self.roi_canvas.create_line(
            *start,
            *end,
            fill="blue",
            width=2,
            tags="line",
        )
        self.last_x, self.last_y = x, y
        points.append(self.last_x)
        points.append(self.last_y)
