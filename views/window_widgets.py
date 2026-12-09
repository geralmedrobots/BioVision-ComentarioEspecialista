"""Referências Tk partilhadas pelas vistas e pelos controladores."""

import tkinter as tk
from tkinter import ttk

from PIL import ImageTk


class WindowWidgets:
    """Contrato dos componentes criados pelas vistas Tk."""

    _gallery_thumbnail_placeholder: tk.PhotoImage
    annotation_tools_frame: ttk.Frame
    aposito_combobox: ttk.Combobox
    aposito_label: tk.Label
    background_button: tk.Button
    backup_manager_button: ttk.Button
    cancelar_comentario_button: tk.Button
    cancelar_form_button: tk.Button
    clean_button: tk.Button
    comentario_button_label: tk.Label
    comentario_text: tk.Text
    dados_frame: tk.LabelFrame
    data_entry: tk.Entry
    data_hora_frame: tk.LabelFrame
    data_label: tk.Label
    delete_vertex_button: ttk.Button
    desbridamento_combobox: ttk.Combobox
    desbridamento_label: tk.Label
    ferida_button: tk.Button
    ferida_frame: tk.Frame
    fit_image_button: ttk.Button
    form_frame: tk.Frame
    gallery_canvas: tk.Canvas
    gallery_cards: list[ttk.Frame]
    gallery_cards_frame: ttk.Frame
    gallery_frame: ttk.Frame
    gallery_images: list[ImageTk.PhotoImage]
    gallery_scrollbar: ttk.Scrollbar
    hora_entry: tk.Entry
    hora_label: tk.Label
    id_ferida_entry: tk.Entry
    id_ferida_label: tk.Label
    idade_entry: tk.Entry
    idade_label: tk.Label
    imagem_frame: tk.LabelFrame
    infetado_button: tk.Button
    insert_vertex_button: ttk.Button
    legenda: ttk.Label
    momento_captura_combobox: ttk.Combobox
    momento_captura_label: tk.Label
    necrotico_button: tk.Button
    patologias_entry: ttk.Combobox
    patologias_label: tk.Label
    redo_roi_button: ttk.Button
    regiao_canvas: tk.Canvas
    regiao_frame: tk.LabelFrame
    roi_label: tk.Label
    roi_stringvar: tk.StringVar
    sao_button: tk.Button
    sexo_combobox: ttk.Combobox
    sexo_label: tk.Label
    submeter_button: tk.Button
    tempo_ferida_combobox: ttk.Combobox
    tempo_ferida_label: tk.Label
    tipo_entry: ttk.Combobox
    tipo_label: tk.Label
    trocar_local_anatomico_button: tk.Button
    undo_roi_button: ttk.Button
    voltar_atras_button: tk.Button
    zoom_in_button: ttk.Button
    zoom_out_button: ttk.Button
