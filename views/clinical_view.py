"""Apresentação do formulário clínico e da seleção anatómica."""

from __future__ import annotations

import os
import tkinter as tk
import tkinter.filedialog
import tkinter.font
from pathlib import Path
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING, Any

# import pyrealsense2 as rs
import numpy as np
from PIL import Image, ImageTk

from security.auth_service import (
    Permission,
    Role,
)
from views.theme import DANGER, INK, PRIMARY, style_action

if TYPE_CHECKING:
    from ComentarioEspecialista import MainWindow


def alterar_imagens_local_anatomico(self: MainWindow) -> None:
    self.images_anatomical_local = [
        not x if isinstance(x, bool) else x for x in self.images_anatomical_local
    ]
    self.redraw_canvas()


def load_image(
    self: MainWindow,
    path: str | Path,
    size: tuple[int, int],
) -> ImageTk.PhotoImage:
    with Image.open(path) as source:
        return ImageTk.PhotoImage(source.resize(size), master=self.window)


def _require_image_asset_path(value: str | bool) -> str:
    if not isinstance(value, str):
        raise RuntimeError("O mapa anatómico contém um caminho de imagem inválido.")
    return value


def save_selection(self: MainWindow, event) -> None:
    scale = self._anatomical_scale
    x = self.regiao_canvas.canvasx(event.x) / scale
    y = self.regiao_canvas.canvasy(event.y) / scale

    if self.images_anatomical_local[1]:
        temporary = list(self.num_click.items())[:64]

    else:
        temporary = list(self.num_click.items())[64:]

    for nome, (num_click, x1, y1, x2, y2, cor) in temporary:
        if x1 <= x <= x2 and y1 <= y <= y2:
            self.num_click[nome][0] += 1
            break

    self.redraw_canvas()


def pop_up_keyboard(self: MainWindow, _) -> None:
    if os.name != "nt":
        return
    keyboard_path = r"C:\Program Files\Common Files\Microsoft Shared\Ink\TabTip.exe"
    if not os.path.isfile(keyboard_path):
        messagebox.showwarning(
            "Teclado virtual indisponível",
            "O teclado virtual não está instalado neste computador.",
            parent=self.window,
        )
        return
    try:
        os.startfile(keyboard_path)
    except OSError:
        messagebox.showwarning(
            "Teclado virtual indisponível",
            "Não foi possível iniciar o teclado virtual.",
            parent=self.window,
        )


def redraw_canvas(self: MainWindow) -> None:
    canvas = self.regiao_canvas
    width, height = self.window.winfo_width(), self.window.winfo_height()
    scale = max(0.25, min(1.0, (height - 170) / 820, width * 0.30 / 500))
    self._anatomical_scale = scale
    panel_width, panel_height = round(250 * scale), round(820 * scale)
    canvas.configure(width=2 * panel_width, height=panel_height)
    canvas.delete("all")

    body = self.images_anatomical_local[1]
    indices = (0, 2) if body else (4, 6)
    image_refs = []
    for column, index in enumerate(indices):
        path = self._require_image_asset_path(self.images_anatomical_local[index])
        with Image.open(path) as source:
            image = source.crop((0, 0, source.width - 250, source.height)) if index == 0 else source
            photo = ImageTk.PhotoImage(image.resize((panel_width, panel_height)), master=canvas)
        image_refs.append(photo)
        canvas.create_image(column * panel_width, 0, anchor="nw", image=photo)
    setattr(canvas, "image_refs", image_refs)

    locations = list(self.num_click.values())
    for clicks, x1, y1, x2, y2, color in locations[:64] if body else locations[64:]:
        if clicks % 2:
            fill = "blue" if body else color
            canvas.create_rectangle(
                x1 * scale,
                y1 * scale,
                x2 * scale,
                y2 * scale,
                fill=fill,
                stipple="gray25",
                outline=fill,
            )


def setup_form_scene(self: MainWindow) -> None:
    self.ferida_frame = tk.Frame(self.window)
    self.ferida_frame.grid_rowconfigure(0, weight=1)
    self.ferida_frame.grid_columnconfigure(0, weight=1)

    self.imagem_frame = tk.LabelFrame(self.ferida_frame, text="Imagem capturada")

    self.form_frame = tk.Frame(self.window)
    self.roi_canvas = tk.Canvas(self.ferida_frame, highlightthickness=0, background="#101820")
    self.roi_canvas.bind("<Configure>", self._on_roi_canvas_resize, add="+")

    def match_stage():
        match self.current_stage:
            case "background":
                return self.roi_background
            case "ferida":
                return self.roi_ferida
            case "infetado":
                return self.roi_infetado
            case "sao":
                return self.roi_sao
            case "necrotico":
                return self.roi_necrotico

    def clean_and_bind():
        self.clean()
        self.roi_canvas.bind("<Button-1>", self.start_draw)
        self.roi_canvas.bind("<B1-Motion>", lambda event: self.draw(event, match_stage()))

    self.clean_button = tk.Button(
        self.form_frame,
        text="Limpar Seleção",
        command=clean_and_bind,
        width=18,
        height=2,
        font=("Segoe UI", 12, "bold"),
    )
    self.annotation_tools_frame = ttk.Frame(self.form_frame)
    self.zoom_in_button = ttk.Button(
        self.annotation_tools_frame,
        text="Ampliar",
        command=lambda: self._zoom_roi(factor=1.15),
    )
    self.zoom_out_button = ttk.Button(
        self.annotation_tools_frame,
        text="Reduzir",
        command=lambda: self._zoom_roi(factor=1 / 1.15),
    )
    self.fit_image_button = ttk.Button(
        self.annotation_tools_frame,
        text="Ajustar",
        command=self._fit_roi_view,
    )
    self.undo_roi_button = ttk.Button(
        self.annotation_tools_frame,
        text="Anular",
        command=self._undo_roi,
    )
    self.redo_roi_button = ttk.Button(
        self.annotation_tools_frame,
        text="Refazer",
        command=self._redo_roi,
    )
    self.vertex_edit_button = ttk.Button(
        self.annotation_tools_frame,
        text="Editar vértices",
        command=self._toggle_roi_edit_mode,
    )
    self.insert_vertex_button = ttk.Button(
        self.annotation_tools_frame,
        text="Inserir vértice",
        command=self._request_vertex_insertion,
    )
    self.delete_vertex_button = ttk.Button(
        self.annotation_tools_frame,
        text="Eliminar vértice",
        command=self._delete_selected_vertex,
    )
    for index, button in enumerate(
        (
            self.zoom_in_button,
            self.zoom_out_button,
            self.fit_image_button,
            self.undo_roi_button,
            self.redo_roi_button,
            self.vertex_edit_button,
            self.insert_vertex_button,
            self.delete_vertex_button,
        )
    ):
        row, column = divmod(index, 2)
        button.grid(row=row, column=column, padx=3, pady=3, sticky="ew")
        self.annotation_tools_frame.grid_columnconfigure(column, weight=1)
    self.backup_manager_button = ttk.Button(
        self.annotation_tools_frame,
        text="Cópias de segurança",
        command=self._open_backup_manager,
    )
    self.backup_manager_button.grid(row=4, column=0, columnspan=2, padx=3, pady=3, sticky="ew")

    self.regiao_frame = tk.LabelFrame(self.form_frame, text="Localização Anatómica Exacta")
    self.regiao_canvas = tk.Canvas(self.regiao_frame, highlightthickness=0, background="#ffffff")
    self.regiao_canvas.bind("<Button-1>", self.save_selection)

    self.data_hora_frame = tk.LabelFrame(self.ferida_frame, text="Data e hora da recolha")

    self.data_label = tk.Label(
        self.data_hora_frame, text="Data (dd/mm/aaaa)", font=("Segoe UI", 13)
    )
    self.data_entry = tk.Entry(self.data_hora_frame, font=("Segoe UI", 13))
    # self.data_entry.bind("<Button-1>", self.pop_up_keyboard)

    self.hora_label = tk.Label(self.data_hora_frame, text="Hora (hh:mm)", font=("Segoe UI", 13))
    self.hora_entry = tk.Entry(self.data_hora_frame, font=("Segoe UI", 13))
    # self.hora_entry.bind("<Button-1>", self.pop_up_keyboard)

    self.dados_frame = tk.LabelFrame(self.form_frame, text="Dados do paciente")

    self.id_ferida_label = tk.Label(self.dados_frame, text="ID da ferida", font=("Segoe UI", 13))
    self.id_ferida_entry = tk.Entry(self.dados_frame, font=("Segoe UI", 13), width=22)
    self.id_ferida_entry.bind("<Button-1>", self.pop_up_keyboard)

    self.aposito_label = tk.Label(
        self.dados_frame, text="Tipo de apósito\n(Retirado)", font=("Segoe UI", 13)
    )
    self.momento_captura_label = tk.Label(
        self.dados_frame, text="Momento de captura", font=("Segoe UI", 13)
    )

    self.aposito_combobox = ttk.Combobox(
        self.dados_frame,
        values=[
            "Clorohexidina",
            "Mel",
            "Iodopovidona",
            "Prata",
            "Cloreto de Dialquil Carbamoil",
        ],
        state="readonly",
        font=("Segoe UI", 13),
        width=22,
    )
    self.momento_captura_combobox = ttk.Combobox(
        self.dados_frame,
        values=["Antes da limpeza", "Após limpeza", "Após desbridamento"],
        state="readonly",
        font=("Segoe UI", 13),
        width=22,
    )
    self.desbridamento_label = tk.Label(
        self.dados_frame,
        text="Realizou            \nDesbridamento?",
        font=("Segoe UI", 13),
    )
    self.tempo_ferida_label = tk.Label(
        self.dados_frame, text="Tempo de ferida?", font=("Segoe UI", 13)
    )
    self.desbridamento_combobox = ttk.Combobox(
        self.dados_frame,
        values=["Não", "Autolítico", "Mecânico", "Cirúrgico", "Enzimático"],
        state="readonly",
        font=("Segoe UI", 13),
        width=22,
    )

    self.tempo_ferida_combobox = ttk.Combobox(
        self.dados_frame,
        values=[">6 semanas", "Desconhecido"],
        state="readonly",
        font=("Segoe UI", 13),
        width=22,
    )

    self.sexo_label = tk.Label(self.dados_frame, text="Sexo", font=("Segoe UI", 13))
    self.sexo_combobox = ttk.Combobox(
        self.dados_frame,
        width=22,
        values=["Feminino", "Masculino"],
        state="readonly",
        font=("Segoe UI", 13),
    )

    self.idade_label = tk.Label(self.dados_frame, text="Idade", font=("Segoe UI", 13))
    self.idade_entry = tk.Entry(
        self.dados_frame,
        validate="key",
        validatecommand=(
            self.window.register(
                lambda valor: (
                    True
                    if valor == ""
                    else (valor if valor.isdigit() and 0 <= int(valor) <= 120 else False)
                )
            ),
            "%P",
        ),
        font=("Segoe UI", 13),
        width=22,
    )
    self.idade_entry.bind("<Button-1>", self.pop_up_keyboard)

    self.patologias_label = tk.Label(
        self.dados_frame, text="Patologias relevantes", font=("Segoe UI", 13)
    )
    # self.patologias_entry = tk.Entry(self.dados_frame,font=("Segoe UI", 13 ),width=22)
    # self.patologias_entry.bind("<Button-1>", self.pop_up_keyboard)
    self.patologias_entry = ttk.Combobox(
        self.dados_frame,
        values=[
            "Nenhuma",
            "Patologias metabólicas",
            "Doenças cardiovasculares",
            "Doenças vasculares periféricas",
            "Doenças respiratórias",
            "Doenças neurológicas",
            "Doenças infeciosas e imunológicas",
            "Doenças renais e hepáticas",
            "Fatores iatrogénicos e terapêuticos",
            "Fatores sistémicos",
            "Fatores comportamentais",
            "Fatores contextuais",
        ],
        state="readonly",
        font=("Segoe UI", 13),
        width=22,
    )

    self.tipo_label = tk.Label(
        self.dados_frame,
        text="Etiologia          \ne tipo da ferida",
        font=("Segoe UI", 13),
    )
    # self.tipo_entry = tk.Entry(self.dados_frame,font=("Segoe UI", 13 ),width=22)
    # self.tipo_entry.bind("<Button-1>", self.pop_up_keyboard)
    self.tipo_entry = ttk.Combobox(
        self.dados_frame,
        values=[
            "Pressão",
            "Arterial",
            "Venosa",
            "Mista",
            "Diabética",
            "Cirúrgica",
            "Traumática",
            "Tumoral",
            "Outras",
        ],
        state="readonly",
        font=("Segoe UI", 13),
        width=22,
    )

    self.comentario_button_label = tk.Label(
        self.dados_frame, text="Comentário", font=("Segoe UI", 13)
    )
    self.comentario_text = tk.Text(
        self.dados_frame,
        width=30,
        height=6,
        font=tkinter.font.Font(family="Arial", size=11),
    )
    self.comentario_text.bind("<Button-1>", self.pop_up_keyboard)

    self.submeter_button = tk.Button(
        self.form_frame,
        text="Submeter Informação",
        command=self.enter_data,
        font=("Segoe UI", 12, "bold"),
        bg=PRIMARY,
        fg="#ffffff",
        activebackground="#24726f",
        activeforeground="#ffffff",
    )

    def unbind_regen():
        action = self._ask_unsaved_action()
        if action == "cancel":
            return
        if action == "save":
            self.enter_data()
            return
        self.cancelar()
        self.roi_canvas.unbind("<Button-1>")
        self.roi_canvas.unbind("<B1-Motion>")
        self.regen_comentar()
        for widget in self.form_frame.winfo_children():
            widget.grid_forget()
        for widget in self.ferida_frame.winfo_children():
            widget.grid_forget()

    self.cancelar_form_button = tk.Button(
        self.form_frame,
        text="Cancelar",
        command=unbind_regen,
        bg=DANGER,
        fg="#ffffff",
        activebackground="#832924",
        activeforeground="#ffffff",
        width=18,
        height=2,
        font=("Segoe UI", 12, "bold"),
    )

    self.voltar_atras_button = tk.Button(
        self.form_frame,
        text="Voltar Atrás",
        command=self.voltar_atras,
        bg="red",
        width=18,
        height=3,
        font=("Segoe UI", 12, "bold"),
        state="normal",
    )

    self.ferida_button = tk.Button(
        self.form_frame,
        text="Avançar",
        command=self.mostrar_necrotico,
        bg=PRIMARY,
        fg="#ffffff",
        activebackground="#24726f",
        activeforeground="#ffffff",
        width=18,
        height=3,
        font=("Segoe UI", 12, "bold"),
        state="normal",
    )

    self.necrotico_button = tk.Button(
        self.form_frame,
        text="Avançar",
        command=self.mostrar_infetado,
        bg=PRIMARY,
        fg="#ffffff",
        activebackground="#24726f",
        activeforeground="#ffffff",
        width=18,
        height=3,
        font=("Segoe UI", 12, "bold"),
        state="normal",
    )

    self.background_button = tk.Button(
        self.form_frame,
        text="Avançar",
        command=self.mostrar_ferida,
        bg=PRIMARY,
        fg="#ffffff",
        activebackground="#24726f",
        activeforeground="#ffffff",
        width=18,
        height=3,
        font=("Segoe UI", 12, "bold"),
        state="normal",
    )

    self.infetado_button = tk.Button(
        self.form_frame,
        text="Avançar",
        command=self.mostrar_sao,
        bg=PRIMARY,
        fg="#ffffff",
        activebackground="#24726f",
        activeforeground="#ffffff",
        width=18,
        height=3,
        font=("Segoe UI", 12, "bold"),
        state="normal",
    )
    self.sao_button = tk.Button(
        self.form_frame,
        text="Avançar",
        command=lambda: self.regen_form_scene(1),
        bg=PRIMARY,
        fg="#ffffff",
        activebackground="#24726f",
        activeforeground="#ffffff",
        width=18,
        height=3,
        font=("Segoe UI", 12, "bold"),
        state="normal",
    )

    self.trocar_local_anatomico_button = tk.Button(
        self.regiao_frame,
        text="Alternar vista",
        font=("Segoe UI", 12, "bold"),
        fg="#2e2e2e",
        bg="#d9d9d9",
        relief="raised",
        bd=2,
        command=self.alterar_imagens_local_anatomico,
    )

    self.cancelar_comentario_button = tk.Button(
        text="Sair",
        command=self.request_close,
        width=18,
        height=2,
        font=("Segoe UI", 12, "bold"),
        bg=DANGER,
        fg="#ffffff",
        activebackground="#832924",
        activeforeground="#ffffff",
    )

    self.roi_stringvar = tk.StringVar()
    self.roi_label = tk.Label(
        self.form_frame,
        textvariable=self.roi_stringvar,
        wraplength=340,
        anchor="w",
        justify=tk.LEFT,
        font=("Segoe UI", 15, "bold"),
    )
    for action in (
        self.submeter_button,
        self.background_button,
        self.ferida_button,
        self.necrotico_button,
        self.infetado_button,
        self.sao_button,
    ):
        style_action(action, PRIMARY)
    for action in (self.cancelar_form_button, self.cancelar_comentario_button):
        style_action(action, DANGER)
    for action in (self.clean_button, self.voltar_atras_button, self.trocar_local_anatomico_button):
        style_action(action, INK)

    self.window.grid_columnconfigure(0, weight=1)
    self.window.grid_columnconfigure(1, weight=0)
    self.form_frame.grid_columnconfigure(0, weight=1)
    self.data_hora_frame.grid_columnconfigure(1, weight=1)
    self.dados_frame.grid_columnconfigure(1, weight=1)

    self.window.grid_rowconfigure(0, weight=1)
    self.form_frame.grid_rowconfigure(0, weight=1)
    self.form_frame.grid_rowconfigure(1, weight=1)


def _disable_roi_events(self: MainWindow) -> None:
    for event in (
        "<Configure>",
        "<Button-1>",
        "<B1-Motion>",
        "<ButtonRelease-1>",
        "<Button-2>",
        "<B2-Motion>",
        "<ButtonRelease-2>",
        "<MouseWheel>",
        "<Button-4>",
        "<Button-5>",
        "<Control-z>",
        "<Control-y>",
        "<KeyPress-plus>",
        "<KeyPress-minus>",
        "<KeyPress-0>",
    ):
        self.roi_canvas.unbind(event)


def regen_form_scene(self: MainWindow, arg):
    if arg == 1:
        for roi_list, key, category in [
            (self.roi_background, "background", "background"),
            (self.roi_ferida, "ferida", "wound"),
            (self.roi_necrotico, "necrotico", "necrotic"),
            (self.roi_infetado, "infetado", "infected"),
            (self.roi_sao, "sao", "healthy"),
        ]:
            if roi_list:
                self.create_mask(category, roi_list)
            else:
                self.images_for_mixed_roi[key] = np.zeros((720, 1280, 3), dtype=np.uint8)
    self.gallery_frame.grid_forget()
    self.clean_button.grid_forget()
    self.annotation_tools_frame.grid_forget()
    self.voltar_atras_button.grid_forget()
    self.ferida_frame.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
    self.ferida_frame.grid_rowconfigure(0, weight=0)
    self.imagem_frame.grid(row=0, column=0, sticky="news", padx=20, pady=5)
    _disable_roi_events(self)
    self.roi_canvas.delete("all")  # apaga todos os itens
    self.roi_canvas.config(width=300, height=225)
    # print(self.image_roi)
    image_preview = self.image_roi.copy()
    image_preview.thumbnail((300, 225), Image.Resampling.LANCZOS)
    image_tk_nova = ImageTk.PhotoImage(image_preview)
    # self.roi_canvas.config(
    #     width=image_tk_nova.width(),
    #     height=image_tk_nova.height(),
    # )
    self.roi_canvas.grid(in_=self.imagem_frame, row=0, column=0, sticky="nw")
    self.create_container = self.roi_canvas.create_image(0, 0, anchor="nw", image=image_tk_nova)
    setattr(self.roi_canvas, "image", image_tk_nova)

    self.necrotico_button.grid_forget()
    self.ferida_button.grid_forget()
    self.background_button.grid_forget()

    self.infetado_button.grid_forget()
    self.sao_button.grid_forget()

    if arg != 0:
        self.roi_label.grid_forget()
        record_path = self.make_path(self.filename)
        if os.path.isfile(record_path):
            json_data = self.load_record_with_recovery(record_path)
            if json_data is None:
                return
        else:
            json_data = {}

        _populate_clinical_form(self, json_data)

    self.regiao_frame.grid(column=2, row=0, sticky="nsew", padx=20, pady=5)
    self.trocar_local_anatomico_button.grid(column=0, row=0, sticky="e", pady=(0, 6))
    self.regiao_canvas.grid(column=0, row=1)
    # self.trocar_local_anatomico_button.grid(column=0,row=0)
    self.redraw_canvas()

    # Frame: Data e Hora
    self.data_hora_frame.grid(row=3, column=0, sticky="new", padx=20, pady=5)
    # expandir a coluna dos Entry

    self.data_label.grid(row=0, column=0, sticky="new", padx=5, pady=2)
    self.data_entry.grid(row=0, column=1, sticky="ew", padx=5, pady=2)

    self.hora_label.grid(row=1, column=0, sticky="new", padx=5, pady=2)
    self.hora_entry.grid(row=1, column=1, sticky="ew", padx=5, pady=2)

    # Frame: Dados do Paciente
    self.dados_frame.grid(row=0, column=1, sticky="news", padx=0, pady=5)

    self.sexo_label.grid(row=0, column=0, sticky="w", padx=5, pady=2)
    self.sexo_combobox.grid(row=0, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.idade_label.grid(row=1, column=0, sticky="w", padx=5, pady=2)
    self.idade_entry.grid(row=1, column=1, sticky="w", padx=5, pady=2, columnspan=2)
    self.patologias_label.grid(row=2, column=0, sticky="w", padx=5, pady=2)
    self.patologias_entry.grid(row=2, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.momento_captura_label.grid(row=7, column=0, sticky="w", padx=5, pady=2)
    self.momento_captura_combobox.grid(row=7, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.tipo_label.grid(row=4, column=0, sticky="w", padx=5, pady=2)
    self.tipo_entry.grid(row=4, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.id_ferida_label.grid(row=3, column=0, sticky="w", padx=5, pady=2)
    self.id_ferida_entry.grid(row=3, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.aposito_label.grid(row=6, column=0, sticky="w", padx=5, pady=2)

    self.aposito_combobox.grid(row=6, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.desbridamento_label.grid(row=8, column=0, sticky="w", padx=5, pady=2)
    self.desbridamento_combobox.grid(row=8, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.tempo_ferida_label.grid(row=5, column=0, sticky="w", padx=5, pady=2)
    self.tempo_ferida_combobox.grid(row=5, column=1, sticky="w", padx=5, pady=2, columnspan=2)

    self.comentario_button_label.grid(row=9, column=0, sticky="wn", padx=5, pady=2)
    self.comentario_text.grid(row=9, column=1, sticky="ews", padx=5, pady=2, columnspan=2)

    self.form_frame.grid_rowconfigure(1, weight=0)
    self.submeter_button.grid(row=1, column=1, pady=10, sticky="sew", padx=(0, 10))
    self.cancelar_form_button.grid(row=1, column=2, pady=10, sticky="sew", padx=20)
    self._saved_form_snapshot = self._form_snapshot()
    self._apply_read_only_form()


def _apply_read_only_form(self: MainWindow) -> None:
    if self.auth_session.role is not Role.REVIEWER:
        return
    for name in (
        "data_entry",
        "hora_entry",
        "sexo_combobox",
        "idade_entry",
        "patologias_entry",
        "tipo_entry",
        "id_ferida_entry",
        "aposito_combobox",
        "momento_captura_combobox",
        "desbridamento_combobox",
        "tempo_ferida_combobox",
        "comentario_text",
    ):
        widget = getattr(self, name, None)
        if widget is not None:
            widget.configure(state=tk.DISABLED)
    for name in (
        "submeter_button",
        "clean_button",
        "voltar_atras_button",
        "undo_roi_button",
        "redo_roi_button",
        "vertex_edit_button",
        "insert_vertex_button",
        "delete_vertex_button",
    ):
        widget = getattr(self, name, None)
        if widget is not None:
            widget.configure(state=tk.DISABLED)


def clear_clinical_form(self: MainWindow) -> None:
    _populate_clinical_form(self, {})
    self.roi_canvas.delete("all")


def _reset_form_after_submission(self: MainWindow) -> None:
    self._clear_clinical_form()

    self._saved_form_snapshot = self._form_snapshot()

    for i in self.window.grid_slaves():
        i.grid_forget()

    for i in self.form_frame.grid_slaves():
        i.grid_forget()

    for i in self.ferida_frame.grid_slaves():
        i.grid_forget()

    self.regen_comentar()


def forget_grid_slaves(self: MainWindow, widget) -> None:
    for i in widget.grid_slaves():
        i.grid_forget()


def reopen(self: MainWindow, n: str) -> None:
    if not self._require_permission(Permission.VIEW_RECORDS):
        return
    self.n = os.path.splitext(n)[0]
    self.filename = self.n + ".json"
    self._active_photo_paths = None
    self._active_record_path = Path(self.make_path(self.filename))
    self._active_mask_path = None
    self._record_version = self.json_repository.fingerprint(self._active_record_path)

    for i in self.window.grid_slaves():
        i.grid_forget()

    for i in self.form_frame.grid_slaves():
        i.grid_forget()

    # Frame principal
    self.ferida_frame.grid(row=0, column=0)
    self.form_frame.grid(row=0, column=1, sticky="nsew", padx=10, pady=10)
    # Image frame
    self.imagem_frame.grid(row=0, column=0, rowspan=3, sticky="nw", padx=20, pady=5)
    try:
        with Image.open(self.make_path(n)) as image:
            self.image_roi = image.convert("RGB")
        json_data = self.load_record_with_recovery(self._active_record_path)
    except OSError:
        messagebox.showerror(
            "Registo indisponível",
            "Não foi possível reabrir o registo selecionado. Verifique o ficheiro e as permissões.",
            parent=self.window,
        )
        return
    if json_data is None:
        return
    self._record_version = self.json_repository.fingerprint(self._active_record_path)
    image_preview = self.image_roi.copy()
    image_preview.thumbnail((480, 360), Image.Resampling.LANCZOS)
    self.image_tk = ImageTk.PhotoImage(image_preview)

    _disable_roi_events(self)
    self.roi_canvas.delete("all")
    self.roi_canvas.grid(in_=self.imagem_frame, row=0, column=0)
    self.roi_canvas.create_image(0, 0, anchor="nw", image=self.image_tk)
    setattr(self.roi_canvas, "image", self.image_tk)

    self.roi_background = json_data.get("roi tecido intacto", [])
    self.roi_ferida = json_data.get("roi da ferida", [])
    self.roi_necrotico = json_data.get("roi tecido necrotico", [])
    self.roi_infetado = json_data.get("roi infetado", [])
    self.roi_sao = json_data.get("roi tecido sao", [])
    _populate_clinical_form(self, json_data)
    self.regen_form_scene(0)

    self._saved_form_snapshot = self._form_snapshot()
    self._apply_read_only_form()


def read_clinical_fields(self: MainWindow) -> dict[str, str]:
    """Lê os valores dos controlos pertencentes à vista clínica."""
    return {
        "data": self.data_entry.get(),
        "hora": self.hora_entry.get(),
        "sexo": self.sexo_combobox.get(),
        "idade": self.idade_entry.get(),
        "patologias": self.patologias_entry.get(),
        "tipo_ferida": self.tipo_entry.get(),
        "id_ferida": self.id_ferida_entry.get(),
        "tipo_aposito": self.aposito_combobox.get(),
        "momento_captura": self.momento_captura_combobox.get(),
        "desbridamento": self.desbridamento_combobox.get(),
        "tempo_ferida": self.tempo_ferida_combobox.get(),
        "comentario": self.comentario_text.get("1.0", tk.END),
    }


def _populate_clinical_form(self: MainWindow, record: dict[str, Any]) -> None:
    for key, entry in (
        ("data", self.data_entry),
        ("hora", self.hora_entry),
        ("idade", self.idade_entry),
        ("id_ferida", self.id_ferida_entry),
    ):
        entry.configure(state=tk.NORMAL)
        entry.delete(0, tk.END)
        entry.insert(0, record.get(key, ""))
    for key, choice in (
        ("sexo", self.sexo_combobox),
        ("patologias", self.patologias_entry),
        ("tipo_ferida", self.tipo_entry),
        ("tempo de ferida", self.tempo_ferida_combobox),
        ("desbridamento", self.desbridamento_combobox),
        ("tipo_aposito", self.aposito_combobox),
        ("momento de captura", self.momento_captura_combobox),
    ):
        choice.set(record.get(key, ""))
    self.comentario_text.configure(state=tk.NORMAL)
    self.comentario_text.delete("1.0", tk.END)
    self.comentario_text.insert("1.0", record.get("comentario", ""))
    for region in self.num_click.values():
        region[0] = 0
    locations = record.get("localizacao", [])
    self.unrecognized_locations = []
    self.invalid_saved_locations = not isinstance(locations, list) or any(
        not isinstance(location, str) for location in locations
    )
    if self.invalid_saved_locations:
        messagebox.showwarning(
            "Localização inválida",
            "A localização anatómica tem um formato inválido. Solicite a verificação dos dados.",
            parent=self.window,
        )
        return
    for location in locations:
        if location in self.num_click:
            self.num_click[location][0] = 1
        else:
            self.unrecognized_locations.append(location)
