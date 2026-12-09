"""Estilos partilhados pelos componentes Tk do BioVision."""

import tkinter as tk
from tkinter import ttk

SURFACE = "#f4f7fa"
INK = "#18324b"
PRIMARY = "#185b58"
DANGER = "#9e3632"
TEXT_ON_ACTION = "#ffffff"
ACTION_HOVER = {PRIMARY: "#24726f", DANGER: "#832924", INK: "#2b4662"}


def style_action(button: tk.Button, background: str) -> None:
    button.configure(
        background=background,
        foreground=TEXT_ON_ACTION,
        activebackground=ACTION_HOVER[background],
        activeforeground=TEXT_ON_ACTION,
        font=("Segoe UI", 11, "bold"),
        width=0,
        height=0,
        padx=14,
        pady=9,
        relief=tk.FLAT,
        borderwidth=0,
        highlightbackground=SURFACE,
        highlightcolor=INK,
        highlightthickness=2,
        takefocus=True,
    )


def configure_theme(root: tk.Tk) -> None:
    root.configure(background=SURFACE)
    root.option_add("*Frame.background", SURFACE)
    root.option_add("*Label.background", SURFACE)
    root.option_add("*Label.foreground", INK)
    root.option_add("*Labelframe.background", SURFACE)
    root.option_add("*Labelframe.foreground", INK)
    root.option_add("*Entry.highlightColor", PRIMARY)
    root.option_add("*Text.highlightColor", PRIMARY)
    style = ttk.Style(root)
    style.configure("TFrame", background=SURFACE)
    style.configure("TLabel", background=SURFACE, foreground=INK)
    style.configure("TButton", padding=(10, 7))
    style.configure("Treeview", rowheight=30)
