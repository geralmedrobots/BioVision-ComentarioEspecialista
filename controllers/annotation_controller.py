"""Navegação e transições da sessão de anotação ROI."""

from __future__ import annotations

import os
from tkinter import messagebox
from typing import TYPE_CHECKING

# import pyrealsense2 as rs
import numpy as np
from PIL import Image, ImageOps, ImageTk

from security.auth_service import (
    Permission,
    Role,
)
from services.clinical_validation import (
    ROI_JSON_KEYS,
    ValidationError,
    validate_roi_points,
)
from services.image_service import (
    AmbiguousImageRecordError,
    fit_image_to_viewport,
    resolve_photo_paths,
)
from services.mask_service import (
    create_mask as build_mask,
)

if TYPE_CHECKING:
    from ComentarioEspecialista import MainWindow


def cancelar(self: MainWindow) -> None:
    self._clear_clinical_form()
    self.forget_grid_slaves(self.window)
    self.forget_grid_slaves(self.form_frame)
    self._saved_form_snapshot = self._form_snapshot()


def voltar_atras(self: MainWindow):
    self.roi_canvas.unbind("<Button-1>")
    self.roi_canvas.unbind("<B1-Motion>")
    match self.current_stage:
        case "ferida":
            self.last_x, self.last_y = None, None
            self.roi_ferida = []
            self.voltar_atras_button.grid_forget()
            self.current_stage = "background"
            self.ferida_button.grid_forget()
            self.roi_scene()
        case "necrotico":
            self.last_x, self.last_y = None, None
            self.roi_necrotico = []
            self.necrotico_button.grid_forget()
            self.mostrar_ferida()
        case "infetado":
            self.last_x, self.last_y = None, None
            self.roi_infetado = []
            self.infetado_button.grid_forget()
            self.mostrar_necrotico()
        case "sao":
            self.last_x, self.last_y = None, None
            self.roi_sao = []
            self.sao_button.grid_forget()
            self.mostrar_infetado()


def mostrar_ferida(self: MainWindow) -> None:
    self.roi_stringvar.set("Selecionar bordas da ferida")

    self.roi_canvas.unbind("<Button-1>")
    self.roi_canvas.unbind("<B1-Motion>")
    if self.roi_background:
        self.create_mask("background", self.roi_background)

    self.current_stage = "ferida"
    self._render_roi_canvas()
    self.background_button.grid_forget()

    self.voltar_atras_button.grid(row=2, column=1, padx=16, pady=3, sticky="ew")
    self.ferida_button.grid(row=1, column=1, padx=16, pady=3, sticky="ew")
    self.roi_canvas.bind("<Button-1>", self.start_draw)
    self.roi_canvas.bind("<B1-Motion>", lambda event: self.draw(event, self.roi_ferida))

    setattr(self.roi_canvas, "image", self.image_tk)


def mostrar_necrotico(self: MainWindow) -> None:
    self.roi_stringvar.set("Selecionar bordas do tecido necrótico")
    self.roi_canvas.unbind("<Button-1>")
    self.roi_canvas.unbind("<B1-Motion>")

    if self.roi_ferida:
        self.create_mask("wound", self.roi_ferida)
    self.current_stage = "necrotico"
    self.ferida_button.grid_forget()

    self.necrotico_button.grid(row=1, column=1, padx=16, pady=3, sticky="ew")

    self._render_roi_canvas()
    setattr(self.roi_canvas, "image", self.image_tk)
    self.roi_canvas.bind("<Button-1>", self.start_draw)
    self.roi_canvas.bind("<B1-Motion>", lambda event: self.draw(event, self.roi_necrotico))


def mostrar_infetado(self: MainWindow) -> None:
    self.roi_stringvar.set("Selecionar bordas do tecido infetado")
    self.roi_canvas.unbind("<Button-1>")
    self.roi_canvas.unbind("<B1-Motion>")
    if self.roi_necrotico:
        self.create_mask("necrotic", self.roi_necrotico)
    self.current_stage = "infetado"
    self.necrotico_button.grid_forget()

    self.infetado_button.grid(row=1, column=1, padx=16, pady=3, sticky="ew")

    self._render_roi_canvas()
    setattr(self.roi_canvas, "image", self.image_tk)
    self.roi_canvas.bind("<Button-1>", self.start_draw)
    self.roi_canvas.bind("<B1-Motion>", lambda event: self.draw(event, self.roi_infetado))


def mostrar_sao(self: MainWindow) -> None:
    self.roi_stringvar.set("Selecionar bordas do tecido são")
    self.roi_canvas.unbind("<Button-1>")
    self.roi_canvas.unbind("<B1-Motion>")
    if self.roi_infetado:
        self.create_mask("infected", self.roi_infetado)
    self.current_stage = "sao"
    self.infetado_button.grid_forget()

    self.sao_button.grid(row=1, column=1, padx=16, pady=3, sticky="ew")

    self._render_roi_canvas()
    setattr(self.roi_canvas, "image", self.image_tk)
    self.roi_canvas.bind("<Button-1>", self.start_draw)
    self.roi_canvas.bind("<B1-Motion>", lambda event: self.draw(event, self.roi_sao))


def create_mask(self: MainWindow, category: str, points: list[int | float]) -> None:
    """Gera uma máscara usando o identificador explícito da categoria ROI."""
    try:
        img = build_mask(category, points)
    except ValidationError as error:
        messagebox.showwarning(
            "Região inválida",
            f"Corrija ou limpe a região selecionada antes de continuar.\n{error}",
            parent=self.window,
        )
        return
    image_attribute, cache_key = {
        "background": ("image_background_roi", "background"),
        "wound": ("image_ferida_roi", "ferida"),
        "necrotic": ("image_necrotico_roi", "necrotico"),
        "infected": ("image_infetado_roi", "infetado"),
        "healthy": ("image_sao_roi", "sao"),
    }[category]
    setattr(self, image_attribute, img)
    self.images_for_mixed_roi[cache_key] = img


def roi_scene(self: MainWindow):
    if not self._require_permission(Permission.VIEW_RECORDS):
        return
    try:
        photo_paths = resolve_photo_paths(
            self.path,
            self.chosen_photo_name,
            registry=getattr(self, "_gallery_registry", None),
        )
    except AmbiguousImageRecordError as error:
        messagebox.showerror(
            "Registo ambíguo",
            str(error),
            parent=self.window,
        )
        return
    except (OSError, ValueError):
        messagebox.showerror(
            "Imagem indisponível",
            "A fotografia selecionada já não está disponível.",
            parent=self.window,
        )
        return

    self._active_record_path = photo_paths.record
    self._active_mask_path = photo_paths.mask
    self._record_version = self.json_repository.fingerprint(photo_paths.record)
    # self.ferida_necrotico = True
    self.legenda.grid_forget()
    self.cancelar_comentario_button.grid_forget()

    self.current_stage = "background"
    self.gallery_frame.grid_forget()
    # Frames principal
    self.ferida_frame.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
    self.ferida_frame.grid_rowconfigure(0, weight=1)

    self.form_frame.grid(row=0, column=1, sticky="ne", padx=(6, 12), pady=16)
    self.form_frame.grid_rowconfigure(0, weight=0)
    self.form_frame.grid_rowconfigure(1, weight=0)

    # Image frame
    # self.imagem_frame.grid(row=0, column=0, sticky="news", padx=20, pady=5)

    chosen_photo_path = str(photo_paths.image)

    try:
        with Image.open(chosen_photo_path) as source:
            original_image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, ValueError):
        messagebox.showerror(
            "Imagem indisponível",
            "Não foi possível abrir a imagem selecionada.",
            parent=self.window,
        )
        return
    self._active_photo_paths = photo_paths
    self.original_image = original_image
    self.roi_canvas.grid(in_=self.ferida_frame, row=0, column=0, sticky="nsew")
    self.window.update_idletasks()
    viewport_size = (
        max(1, self.roi_canvas.winfo_width()),
        max(1, self.roi_canvas.winfo_height()),
    )
    if min(viewport_size) <= 1:
        viewport_size = (1280, 720)
    self.image_roi, self.image_transform = fit_image_to_viewport(
        original_image,
        viewport_size,
    )
    self._roi_undo = {}
    self._roi_redo = {}
    self._roi_stroke_snapshot = None
    self._pan_start = None
    self.image_tk = ImageTk.PhotoImage(image=self.image_roi)

    self.create_container = self.roi_canvas.create_image(0, 0, anchor="nw", image=self.image_tk)
    setattr(self.roi_canvas, "image", self.image_tk)

    self.filename = photo_paths.record.name

    record_path = photo_paths.record
    if os.path.isfile(record_path):
        json_data = self.load_record_with_recovery(record_path)
        if json_data is None:
            return
        self._record_version = self.json_repository.fingerprint(record_path)
    else:
        json_data = {}
    try:
        roi_values = {
            category: validate_roi_points(json_data.get(json_key, []), category)
            for category, json_key in ROI_JSON_KEYS.items()
        }
    except ValidationError as error:
        messagebox.showerror(
            "Anotação inválida",
            str(error),
            parent=self.window,
        )
        return

    self._draw_roi_outline(roi_values["background"])

    self.last_x, self.last_y = None, None
    self.roi_background = roi_values["background"]
    self.roi_ferida = roi_values["wound"]
    self.roi_necrotico = roi_values["necrotic"]
    self.roi_infetado = roi_values["infected"]
    self.roi_sao = roi_values["healthy"]
    self._saved_form_snapshot = self._form_snapshot()

    for key in self.images_for_mixed_roi:
        self.images_for_mixed_roi[key] = np.zeros((720, 1280, 3), dtype=np.uint8)

    # self.roi_canvas.bind("<Button-1>", self.start_draw)
    # self.roi_canvas.bind(
    #     "<B1-Motion>", lambda event: self.draw(event, self.roi_background)
    # )

    self.roi_label.grid(row=0, column=1, sticky="we", padx=20)
    self.roi_stringvar.set("Selecionar Background")
    self.background_button.grid(row=1, column=1, sticky="ew", padx=16, pady=3)
    self.cancelar_form_button.grid(row=7, column=1, sticky="ew", padx=16, pady=(8, 3))
    self.clean_button.grid(row=4, column=1, sticky="ew", padx=16, pady=3)
    self.roi_canvas.bind("<Button-1>", self.start_draw)
    self.roi_canvas.bind("<B1-Motion>", lambda event: self.draw(event, self.roi_background))
    self.roi_canvas.bind("<ButtonRelease-1>", self._finish_roi_stroke)
    self.roi_canvas.bind("<Configure>", self._on_roi_canvas_resize)
    self.roi_canvas.bind("<Button-2>", self._start_roi_pan)
    self.roi_canvas.bind("<B2-Motion>", self._move_roi_pan)
    self.roi_canvas.bind("<ButtonRelease-2>", self._end_roi_pan)
    self.roi_canvas.bind("<MouseWheel>", self._zoom_roi_wheel)
    self.roi_canvas.bind("<Button-4>", self._zoom_roi_wheel)
    self.roi_canvas.bind("<Button-5>", self._zoom_roi_wheel)
    self.roi_canvas.bind("<Control-z>", self._undo_roi)
    self.roi_canvas.bind("<Control-y>", self._redo_roi)
    self.roi_canvas.bind("<KeyPress-plus>", lambda _event: self._zoom_roi(factor=1.15))
    self.roi_canvas.bind("<KeyPress-minus>", lambda _event: self._zoom_roi(factor=1 / 1.15))
    self.roi_canvas.bind("<KeyPress-0>", self._fit_roi_view)
    self.annotation_tools_frame.grid(row=5, column=1, padx=10, pady=4, sticky="ew")
    self._apply_read_only_form()


def clean(self: MainWindow):
    if self.auth_session.role is Role.REVIEWER:
        return
    current_points = self._active_roi_points()
    if current_points:
        self._record_roi_undo(current_points)
    if self.current_stage == "ferida":
        self.roi_ferida.clear()
        cache_key = "ferida"
    elif self.current_stage == "necrotico":
        self.roi_necrotico.clear()
        cache_key = "necrotico"
    elif self.current_stage == "background":
        self.roi_background.clear()
        cache_key = "background"
    elif self.current_stage == "infetado":
        self.roi_infetado.clear()
        cache_key = "infetado"
    else:
        self.roi_sao.clear()
        cache_key = "sao"

    self.images_for_mixed_roi[cache_key] = np.zeros((720, 1280, 3), dtype=np.uint8)
    self.roi_canvas.delete("line")
