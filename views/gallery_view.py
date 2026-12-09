"""Apresentação e navegação da galeria de fotografias."""

from __future__ import annotations

import queue
import tkinter as tk
import tkinter.filedialog
import tkinter.font
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

# import pyrealsense2 as rs
from PIL import Image, ImageOps, ImageTk

from security.auth_service import (
    Role,
)
from services.image_service import (
    ImageAssociationError,
    ImageIdentityConflictError,
    ImageRecordRegistry,
    PhotoIndex,
    is_record_reviewed,
    list_photos,
    load_thumbnail,
)
from services.json_repository import (
    JsonRepositoryError,
)

if TYPE_CHECKING:
    from ComentarioEspecialista import MainWindow


def _on_gallery_mousewheel(self: MainWindow, event):
    """Desloca a galeria com a roda do rato e teclas de navegação."""
    if event.num == 4:
        units = -1
    elif event.num == 5:
        units = 1
    elif event.keysym == "Prior":
        self.gallery_canvas.yview_scroll(-1, "pages")
        return "break"
    elif event.keysym == "Next":
        self.gallery_canvas.yview_scroll(1, "pages")
        return "break"
    elif event.keysym == "Home":
        self.gallery_canvas.yview_moveto(0)
        return "break"
    elif event.keysym == "End":
        self.gallery_canvas.yview_moveto(1)
        return "break"
    else:
        delta = getattr(event, "delta", 0)
        if not delta:
            return None
        units = -1 if delta > 0 else 1
        units *= max(1, abs(delta) // 120)

    self.gallery_canvas.yview_scroll(units, "units")
    return "break"


def _on_gallery_pointer_press(self: MainWindow, event):
    """Regista o início de um gesto vertical na galeria."""
    if isinstance(
        getattr(event, "widget", None),
        (tk.Scrollbar, ttk.Scrollbar),
    ):
        return None
    self._gallery_drag_start_y = event.y_root
    self._gallery_drag_start_view = self.gallery_canvas.yview()[0]
    self._gallery_dragged = False
    return None


def _on_gallery_pointer_motion(self: MainWindow, event):
    """Desloca a galeria ao arrastar com rato ou ecrã tátil."""
    if not hasattr(self, "_gallery_drag_start_y"):
        return None

    distance = event.y_root - self._gallery_drag_start_y
    if not self._gallery_dragged and abs(distance) < 8:
        return None

    self._gallery_dragged = True
    bounds = self.gallery_canvas.bbox("all")
    if bounds is None:
        return "break"

    content_height = bounds[3] - bounds[1]
    scrollable_height = content_height - self.gallery_canvas.winfo_height()
    if scrollable_height > 0:
        fraction = self._gallery_drag_start_view - distance / scrollable_height
        self.gallery_canvas.yview_moveto(min(1.0, max(0.0, fraction)))
    return "break"


def _on_gallery_pointer_release(self: MainWindow, _event):
    """Evita ativar uma fotografia quando o gesto foi um arrasto."""
    dragged = getattr(self, "_gallery_dragged", False)
    for attribute in ("_gallery_drag_start_y", "_gallery_drag_start_view"):
        if hasattr(self, attribute):
            delattr(self, attribute)
    self._gallery_dragged = False
    return "break" if dragged else None


def _layout_gallery_cards(self: MainWindow, available_width=None) -> None:
    """Distribui cartões em colunas que se adaptam à largura visível."""
    cards = getattr(self, "gallery_cards", ())
    if not cards:
        return

    if available_width is None or available_width <= 1:
        available_width = self.gallery_cards_frame.winfo_width()
        if available_width <= 1:
            available_width = self.window.winfo_screenwidth()
    card_width = cards[0].winfo_reqwidth()
    if card_width <= 1:
        # A geometria pedida só fica disponível depois do primeiro ciclo Tk.
        card_width = 220 + 16
    gap = 16
    columns = max(1, (available_width + gap) // (card_width + gap))
    if columns == getattr(self, "_gallery_column_count", 0):
        return

    for index, card in enumerate(cards):
        row, column = divmod(index, columns)
        card.grid_configure(row=row, column=column, sticky="nsew")
    for column in range(max(columns, getattr(self, "_gallery_column_count", 0))):
        active = column < columns
        self.gallery_cards_frame.grid_columnconfigure(
            column,
            weight=1 if active else 0,
            uniform="BioVisionGallery" if active else "",
        )
    self._gallery_column_count = columns


def _resize_gallery_content(self: MainWindow, event: tk.Event, cards_window: int) -> None:
    """Mantém o conteúdo da galeria alinhado ao canvas redimensionado."""
    self.gallery_canvas.itemconfigure(cards_window, width=event.width)
    self._layout_gallery_cards(event.width)


def _on_gallery_scroll(self: MainWindow, first: str | float, last: str | float) -> None:
    """Atualiza a barra e agenda miniaturas adicionais perto do fim."""
    self.gallery_scrollbar.set(first, last)
    if (
        self._gallery_next_index < len(self._gallery_photo_names)
        and not self._gallery_load_pending
        and (
            float(last) >= 0.85
            or (
                self.gallery_canvas.bbox("all") is not None
                and self.gallery_canvas.bbox("all")[3] <= self.gallery_canvas.winfo_height()
            )
        )
    ):
        self._gallery_load_pending = True
        generation = self._gallery_generation
        self.window.after_idle(lambda: self._load_gallery_batch(generation))


def _load_gallery_batch(self: MainWindow, generation: int) -> None:
    """Creates a bounded number of cards without decoding images on Tk."""
    self._gallery_load_pending = False
    if generation != self._gallery_generation:
        return
    start = self._gallery_next_index
    stop = min(start + self._gallery_batch_size, len(self._gallery_photo_names))
    for index in range(start, stop):
        self._create_gallery_card(self._gallery_photo_names[index])
    self._gallery_next_index = stop
    self._layout_gallery_cards()
    self.gallery_canvas.configure(scrollregion=self.gallery_canvas.bbox("all"))


def _schedule_gallery_thumbnail_poll(self: MainWindow, generation: int) -> None:
    if generation != self._gallery_generation or self._gallery_thumbnail_poll_scheduled:
        return
    self._gallery_thumbnail_poll_scheduled = True
    self.window.after(30, lambda: self._drain_gallery_thumbnail_results(generation))


def _publish_gallery_thumbnail(
    self: MainWindow,
    generation: int,
    photo_name: str,
    future: Future[Image.Image],
) -> None:
    if generation != self._gallery_generation:
        return
    try:
        thumbnail = future.result()
    except (OSError, ValueError):
        thumbnail = None
    self._thumbnail_results.put((generation, photo_name, thumbnail))


def _discard_gallery_thumbnail_results(self: MainWindow) -> None:
    for job in self._thumbnail_jobs.values():
        job.cancel()
    self._thumbnail_jobs.clear()
    while True:
        try:
            self._thumbnail_results.get_nowait()
        except queue.Empty:
            return


def _drain_gallery_thumbnail_results(self: MainWindow, generation: int) -> None:
    if generation != self._gallery_generation:
        return
    self._gallery_thumbnail_poll_scheduled = False
    while True:
        try:
            result_generation, photo_name, thumbnail = self._thumbnail_results.get_nowait()
        except queue.Empty:
            break
        if result_generation != generation:
            continue
        self._thumbnail_jobs.pop(photo_name, None)
        self._gallery_thumbnail_pending -= 1
        button = self._gallery_thumbnail_buttons.get(photo_name)
        if button is None or not button.winfo_exists():
            continue
        if thumbnail is None:
            button.configure(text=f"{photo_name}\nImagem indisponível")
            continue
        if self._gallery_thumbnail_statuses[photo_name] == "Já comentada":
            thumbnail = ImageOps.grayscale(thumbnail)
        photo = ImageTk.PhotoImage(thumbnail)
        button.configure(image=photo)
        setattr(button, "image", photo)
        self.gallery_images.append(photo)

    if self._gallery_thumbnail_pending:
        self._schedule_gallery_thumbnail_poll(generation)


def _create_gallery_card(self: MainWindow, photo_name: str) -> None:
    generation = self._gallery_generation
    card = ttk.Frame(self.gallery_cards_frame, padding=8, relief="solid")
    card.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
    self.gallery_cards.append(card)

    if photo_name in self._gallery_ambiguous_photos:
        conflict = self._gallery_registry.conflicts.get(photo_name)
        status = (
            "Identidade por validar"
            if isinstance(conflict, ImageIdentityConflictError)
            else "Registo ambíguo"
        )
    else:
        paths = self._gallery_photo_paths[photo_name]
        is_commented = is_record_reviewed(
            paths.record.name,
            self._gallery_commented_records,
        )
        if not is_commented and paths.record.is_file():
            try:
                is_commented = bool(
                    str(
                        self.json_repository.load(paths.record).get(
                            "comentario",
                            "",
                        )
                    ).strip()
                )
            except JsonRepositoryError:
                is_commented = False
        status = (
            "Já comentada"
            if is_commented
            else ("Continuar anotação" if paths.record.is_file() else "Nova anotação")
        )

    button = tk.Button(
        card,
        text=f"{photo_name}\n{status}",
        image=self._gallery_thumbnail_placeholder,
        compound="top",
        wraplength=210,
        width=220,
        height=195,
        font=("Segoe UI", 10),
        command=partial(
            self._resolve_gallery_photo_conflict
            if photo_name in self._gallery_ambiguous_photos
            else self._select_gallery_photo,
            photo_name,
        ),
    )
    button.grid(row=0, column=0, sticky="nsew")
    if self._gallery_registry.has_previous_association(photo_name):
        ttk.Button(
            card,
            text="Restaurar associação anterior",
            command=partial(self._restore_gallery_photo_association, photo_name),
        ).grid(row=1, column=0, sticky="ew", pady=(6, 0))
    self._gallery_thumbnail_buttons[photo_name] = button
    self._gallery_thumbnail_statuses[photo_name] = status
    if self._thumbnail_executor is None:
        self._thumbnail_executor = ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="biovision-thumbnail",
        )
    future = self._thumbnail_executor.submit(
        load_thumbnail,
        self.make_path(photo_name),
    )
    self._thumbnail_jobs[photo_name] = future

    def publish_thumbnail(completed: Future[Image.Image]) -> None:
        self._publish_gallery_thumbnail(
            current,
            name,
            completed,
        )

    name = photo_name
    current = generation
    future.add_done_callback(publish_thumbnail)
    self._gallery_thumbnail_pending += 1
    self._schedule_gallery_thumbnail_poll(generation)
    self._bind_gallery_navigation(card)


def _bind_gallery_navigation(self: MainWindow, widget) -> None:
    """Liga navegação por scroll, toque e teclado aos widgets da galeria."""
    tag = "BioVisionGallery"
    widget_tags = widget.bindtags()
    if tag not in widget_tags:
        widget.bindtags((widget_tags[0], tag, *widget_tags[1:]))
    for child in widget.winfo_children():
        self._bind_gallery_navigation(child)


def regen_comentar(self: MainWindow):
    self._gallery_generation = getattr(self, "_gallery_generation", 0) + 1
    self._discard_gallery_thumbnail_results()
    self._gallery_load_pending = False
    for i in self.window.grid_slaves():
        i.grid_forget()
    if hasattr(self, "gallery_frame"):
        self.gallery_frame.destroy()
    self.gallery_images = []
    self._gallery_thumbnail_buttons = {}
    self._gallery_thumbnail_statuses = {}
    self._gallery_thumbnail_pending = 0
    self._gallery_thumbnail_poll_scheduled = False

    try:
        photos = list_photos(self.path)
        photo_index = PhotoIndex.from_names(photos)
        photo_registry = ImageRecordRegistry(self.path)
    except OSError:
        messagebox.showerror(
            "Pasta indisponível",
            "Não foi possível ler a pasta ou as associações das fotografias.",
            parent=self.window,
        )
        return

    try:
        with open(
            self.make_path("ja_comentado", ".txt"),
            encoding="utf-8",
        ) as file:
            commented_records = {line.strip() for line in file if line.strip()}
    except FileNotFoundError:
        commented_records = set()
    except OSError:
        commented_records = set()
        messagebox.showwarning(
            "Estado dos comentários indisponível",
            "Não foi possível ler o estado dos comentários existentes.",
            parent=self.window,
        )

    try:
        photo_paths, ambiguous_photos = photo_registry.resolve_all(
            photos,
            index=photo_index,
        )
    except ImageAssociationError:
        messagebox.showerror(
            "Associações indisponíveis",
            "Não foi possível guardar a identificação das fotografias.",
            parent=self.window,
        )
        return

    self._gallery_photo_names = photos
    self._gallery_photo_paths = photo_paths
    self._gallery_ambiguous_photos = ambiguous_photos
    self._gallery_registry = photo_registry
    self._gallery_commented_records = commented_records
    self._gallery_next_index = 0
    self._gallery_batch_size = 24

    self.gallery_frame = ttk.Frame(self.window, padding=12)
    self.gallery_frame.grid(row=0, column=0, sticky="nsew")
    self.gallery_frame.grid_columnconfigure(0, weight=1)
    self.gallery_frame.grid_columnconfigure(1, weight=0)
    self.gallery_frame.grid_rowconfigure(1, weight=1)
    self.window.grid_columnconfigure(0, weight=1)
    self.window.grid_rowconfigure(0, weight=1)

    heading = ttk.Label(
        self.gallery_frame,
        text=(
            f"Fotografias disponíveis: {len(photos)}    ·    Sessão: {self.auth_session.username}"
        ),
        font=("Segoe UI", 18, "bold"),
    )
    heading.grid(row=0, column=0, sticky="w", padx=8, pady=(4, 12))
    if self.auth_session.role is Role.ADMINISTRATOR:
        ttk.Button(
            self.gallery_frame,
            text="Gerir contas",
            command=self._open_user_manager,
        ).grid(row=0, column=1, sticky="e", padx=8, pady=(4, 12))

    gallery_body = ttk.Frame(self.gallery_frame)
    gallery_body.grid(row=1, column=0, sticky="nsew")
    gallery_body.grid_columnconfigure(0, weight=1)
    gallery_body.grid_rowconfigure(0, weight=1)
    self.gallery_canvas = tk.Canvas(
        gallery_body,
        background="#f3f6f8",
        highlightthickness=0,
    )
    scrollbar = ttk.Scrollbar(
        gallery_body,
        orient="vertical",
        command=self.gallery_canvas.yview,
        style="BioVision.Vertical.TScrollbar",
    )
    ttk.Style(self.window).configure(
        "BioVision.Vertical.TScrollbar",
        width=18,
    )
    self.gallery_scrollbar = scrollbar
    self.gallery_canvas.configure(yscrollcommand=self._on_gallery_scroll)
    self.gallery_canvas.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")

    cards_frame = ttk.Frame(self.gallery_canvas, padding=8)
    # Com uma imagem, o Tk interpreta a largura e a altura dos botões em pixels.
    # Sem ela, usa caracteres e linhas até a miniatura chegar do worker.
    self._gallery_thumbnail_placeholder = tk.PhotoImage(
        master=self.gallery_canvas, width=200, height=113
    )
    self.gallery_cards_frame = cards_frame
    self.gallery_cards = []
    self._gallery_column_count = 0
    cards_window = self.gallery_canvas.create_window((0, 0), window=cards_frame, anchor="nw")
    cards_frame.bind(
        "<Configure>",
        lambda _event: self.gallery_canvas.configure(scrollregion=self.gallery_canvas.bbox("all")),
    )
    self.gallery_canvas.bind(
        "<Configure>",
        lambda event: self._resize_gallery_content(event, cards_window),
    )
    self.window.bind_class(
        "BioVisionGallery",
        "<MouseWheel>",
        self._on_gallery_mousewheel,
    )
    self.window.bind_class(
        "BioVisionGallery",
        "<Button-4>",
        self._on_gallery_mousewheel,
    )
    self.window.bind_class(
        "BioVisionGallery",
        "<Button-5>",
        self._on_gallery_mousewheel,
    )
    self.window.bind_class(
        "BioVisionGallery",
        "<ButtonPress-1>",
        self._on_gallery_pointer_press,
    )
    self.window.bind_class(
        "BioVisionGallery",
        "<B1-Motion>",
        self._on_gallery_pointer_motion,
    )
    self.window.bind_class(
        "BioVisionGallery",
        "<ButtonRelease-1>",
        self._on_gallery_pointer_release,
    )
    for key in ("<Prior>", "<Next>", "<Home>", "<End>"):
        self.window.bind_class(
            "BioVisionGallery",
            key,
            self._on_gallery_mousewheel,
        )
    self.gallery_images = []

    if not photos:
        ttk.Label(
            cards_frame,
            text="Não foram encontradas fotografias nesta pasta.",
            font=("Segoe UI", 13),
        ).grid(row=0, column=0, sticky="w", padx=8, pady=8)
    else:
        self._load_gallery_batch(self._gallery_generation)

    self._bind_gallery_navigation(self.gallery_frame)
    self._layout_gallery_cards()
    self.gallery_canvas.configure(scrollregion=self.gallery_canvas.bbox("all"))
    self.legenda = ttk.Label(
        self.gallery_frame,
        text="Selecione uma fotografia para iniciar ou continuar a anotação.",
    )
    self.legenda.grid(row=2, column=0, sticky="w", padx=8, pady=8)
    self.cancelar_comentario_button.grid(column=0, row=3, sticky="e", padx=8, pady=(4, 8))
