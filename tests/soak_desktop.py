"""Exercita a mesma janela Tk durante um intervalo definido, com dados sintéticos."""

import argparse
import json
import time
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from ComentarioEspecialista import MainWindow
from security.auth_service import AuthService
from views.theme import configure_theme


def _gallery_ready(root: tk.Tk, app: MainWindow) -> None:
    deadline = time.monotonic() + 10
    while not app.gallery_images:
        root.update()
        if time.monotonic() >= deadline:
            raise RuntimeError("A galeria não apresentou uma miniatura.")
        time.sleep(0.01)


def run(seconds: float) -> None:
    with TemporaryDirectory(prefix="biovision-estabilidade-") as directory:
        base = Path(directory)
        dataset = base / "imagens"
        dataset.mkdir()
        with Image.new("RGB", (1920, 1080), "#76635d") as source:
            source.save(dataset / "sintetica.png")
        auth = AuthService(base / "contas" / "accounts.json", session_timeout_seconds=3600)
        password = "Palavra-passe sintética 123!"
        auth.provision_initial_administrator("administracao", password)
        session = auth.authenticate("administracao", password)
        root = tk.Tk()
        configure_theme(root)
        errors: list[tuple] = []
        root.report_callback_exception = lambda *error: errors.append(error)
        with patch("tkinter.filedialog.askdirectory", return_value=str(dataset)):
            app = MainWindow(root, auth, session)
        root.attributes("-fullscreen", False)
        cycles = 0
        start = time.monotonic()
        try:
            while time.monotonic() - start < seconds:
                root.geometry("1280x720")
                _gallery_ready(root, app)
                app._gallery_thumbnail_buttons["sintetica.png"].invoke()
                root.update()
                app.zoom_in_button.invoke()
                root.geometry("1050x650")
                root.update()
                if app.image_transform is None or app.image_transform.viewport_size != (
                    app.roi_canvas.winfo_width(),
                    app.roi_canvas.winfo_height(),
                ):
                    raise AssertionError("O viewport ficou dessincronizado.")
                app.fit_image_button.invoke()
                app.cancelar_form_button.invoke()
                root.update()
                if errors:
                    raise RuntimeError(errors)
                cycles += 1
            elapsed = time.monotonic() - start
        finally:
            app.request_close()
        if app.audit_service is None or app.audit_service.verify() != 2:
            raise AssertionError("A sessão não ficou registada corretamente.")
        print(json.dumps({"duracao_segundos": round(elapsed, 2), "ciclos": cycles}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--segundos", type=float, default=120)
    run(parser.parse_args().segundos)
