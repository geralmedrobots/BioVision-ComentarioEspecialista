"""Integração do fluxo clínico com widgets reais e um conjunto sintético."""

import json
import os
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import pytest
from PIL import Image, ImageGrab

import ComentarioEspecialista as desktop
from ComentarioEspecialista import MainWindow
from security.auth_service import (
    AuthenticationError,
    AuthorizationError,
    AuthService,
    Permission,
    Role,
)
from services.audit_service import AuditService
from services.clinical_validation import ROI_JSON_KEYS
from services.json_repository import JsonRepository
from services.mask_service import MASK_COLORS
from views.account_view import AccountManagerDialog
from views.backup_view import BackupManagerDialog
from views.login_view import LoginDialog
from views.theme import configure_theme


def _pump_until(root, condition):
    deadline = time.monotonic() + 8
    while not condition():
        root.update()
        if time.monotonic() > deadline:
            pytest.fail("A interface não concluiu a operação no tempo previsto.")
        time.sleep(0.01)
    root.update()


def _capture(widget, name):
    directory = os.getenv("BIOVISION_CAPTURAS")
    if not directory:
        return
    widget.update()
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    bounds = (x, y, x + widget.winfo_width(), y + widget.winfo_height())
    with ImageGrab.grab(bbox=bounds) as screenshot:
        screenshot.save(Path(directory) / f"{name}.png")


def _tk_root():
    try:
        return tk.Tk()
    except tk.TclError as error:
        if os.getenv("BIOVISION_EXIGIR_ECRA"):
            pytest.fail(f"O ambiente gráfico é obrigatório: {error}")
        pytest.skip(f"Ambiente gráfico indisponível: {error}")


def test_public_launcher_recovers_from_incorrect_password(tmp_path, monkeypatch):
    root = _tk_root()
    password = "Palavra-passe sintética 123!"
    account_path = tmp_path / "BioVision" / "accounts.json"
    monkeypatch.setattr(desktop, "default_account_path", lambda: account_path)
    AuthService(account_path).provision_initial_administrator("administracao", password)
    monkeypatch.setattr(desktop.tk, "Tk", lambda: root)
    monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(tmp_path))
    warnings = []
    errors = []
    monkeypatch.setattr(
        messagebox, "showwarning", lambda title, *_args, **_kw: warnings.append(title)
    )
    monkeypatch.setattr(messagebox, "showerror", lambda title, *_args, **_kw: errors.append(title))
    root.report_callback_exception = lambda *error: errors.append(error)

    def close_window():
        close_command = root.protocol("WM_DELETE_WINDOW")
        if close_command:
            root.tk.call(close_command)
        else:
            root.after(20, close_window)

    def login_twice():
        dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
        username, entry = (
            child for child in dialog.winfo_children() if child.winfo_class() == "TEntry"
        )
        button = next(
            item
            for frame in dialog.winfo_children()
            for item in frame.winfo_children()
            if item.winfo_class() == "TButton" and item.cget("text") == "Continuar"
        )
        username.insert(0, "administracao")
        entry.insert(0, "Palavra-passe incorreta")
        button.invoke()
        entry.insert(0, password)
        button.invoke()
        root.after(100, close_window)

    timer = root.after(8000, root.destroy)
    root.after(60, login_twice)
    try:
        desktop.main()
    finally:
        try:
            root.after_cancel(timer)
            root.destroy()
        except tk.TclError:
            pass
    assert warnings == ["Acesso não autorizado"]
    assert not errors, errors
    ledger = AuditService(tmp_path / ".biovision-audit.jsonl")
    assert ledger.verify() == 2


def test_clinical_desktop_workflow(tmp_path, monkeypatch):
    root = _tk_root()
    dataset = tmp_path / "imagens"
    dataset.mkdir()
    with Image.linear_gradient("L").convert("RGB").resize((1920, 1080)) as image:
        image.save(dataset / "sintetica.png")
    auth = AuthService(tmp_path / "contas" / "accounts.json")
    password = "Palavra-passe sintética 123!"

    def unexpected_dialog(title, text, **_):
        pytest.fail(f"{title} — {text}")

    monkeypatch.setattr(filedialog, "askdirectory", lambda **_: str(dataset))
    monkeypatch.setattr(messagebox, "showerror", unexpected_dialog)
    monkeypatch.setattr(messagebox, "showwarning", unexpected_dialog)
    monkeypatch.setattr(messagebox, "showinfo", lambda *_, **__: None)
    monkeypatch.setattr(messagebox, "askyesno", lambda *_, **__: True)
    callback_errors = []
    root.report_callback_exception = lambda *error: callback_errors.append(error)
    app = None
    try:
        root.withdraw()
        configure_theme(root)
        login = LoginDialog(root, auth)
        root.update()
        assert login.window.winfo_viewable()
        _capture(login.window, "autenticacao")
        login.username.insert(0, "administracao")
        login.password.insert(0, password)
        assert login.confirm_password is not None
        login.confirm_password.insert(0, password)
        login.authenticate()
        assert login.result is not None
        root.deiconify()
        app = MainWindow(root, auth, login.result)
        root.attributes("-fullscreen", False)
        dimensions = os.getenv("BIOVISION_GEOMETRIA", "1280x720")
        root.geometry(dimensions)
        _pump_until(root, lambda: len(app.gallery_images) == 1)
        _capture(root, "galeria")
        old_session = login.result
        auth.logout(old_session)

        def reauthenticate():
            dialog = next(
                child for child in root.winfo_children() if isinstance(child, tk.Toplevel)
            )
            entries = [
                child for child in dialog.winfo_children() if child.winfo_class() == "TEntry"
            ]
            entries[0].insert(0, "administracao")
            entries[1].insert(0, password)
            for frame in dialog.winfo_children():
                for widget in frame.winfo_children():
                    if widget.winfo_class() == "TButton" and widget.cget("text") == "Continuar":
                        widget.invoke()
                        return

        root.after(60, reauthenticate)
        app._check_session_expiry()
        assert app.auth_session != old_session
        login.result = app.auth_session
        account = AccountManagerDialog(root, auth, login.result, app.audit_service)
        assert account.users_table.get_children()
        account.new_username.insert(0, "revisor-sintetico")
        account.new_password.insert(0, password)
        account.new_role.set("Revisor")
        account.create_user()
        reviewer = auth.authenticate("revisor-sintetico", password)
        assert reviewer.role is Role.REVIEWER
        account.users_table.selection_set("revisor-sintetico")
        root.update()
        account.role_choice.set("Especialista")
        account.change_role()
        with pytest.raises(AuthorizationError):
            auth.require(reviewer, Permission.VIEW_RECORDS)
        assert auth.authenticate("revisor-sintetico", password).role is Role.SPECIALIST
        account.users_table.selection_set("revisor-sintetico")
        account.toggle_enabled()
        with pytest.raises(AuthenticationError):
            auth.authenticate("revisor-sintetico", password)
        account.users_table.selection_set("revisor-sintetico")
        account.toggle_enabled()
        account.users_table.selection_set("revisor-sintetico")
        new_password = "Nova palavra-passe sintética 456!"
        account.reset_password.insert(0, new_password)
        account.change_selected_password()
        assert auth.authenticate("revisor-sintetico", new_password).role is Role.SPECIALIST
        _capture(account.window, "contas")
        account.window.destroy()
        assert app.gallery_cards[0].winfo_reqwidth() <= 400
        app._gallery_thumbnail_buttons["sintetica.png"].invoke()
        root.update()
        app.cancelar_form_button.invoke()
        _pump_until(root, lambda: len(app.gallery_images) == 1)
        assert app.gallery_frame.winfo_viewable()
        app._gallery_thumbnail_buttons["sintetica.png"].invoke()
        root.update()
        _capture(root, "editor")
        assert min(app.roi_canvas.winfo_width(), app.roi_canvas.winfo_height()) > 1
        assert app.roi_canvas.winfo_width() >= root.winfo_width() * 0.6
        for control in (app.background_button, app.clean_button, app.cancelar_form_button):
            assert str(control.cget("takefocus")) == "1"
            assert control.winfo_viewable()
            assert control.winfo_height() >= 30
        root.geometry("1000x650")
        root.update()
        assert app.image_transform.viewport_size == (
            app.roi_canvas.winfo_width(),
            app.roi_canvas.winfo_height(),
        )
        root.geometry(dimensions)
        root.update()

        canvas = app.roi_canvas

        def pointer(sequence, x, y):
            canvas.event_generate(sequence, x=round(x), y=round(y))
            root.update()

        def annotation_pointer(sequence, x, y):
            coords = app.image_transform.annotation_to_viewport((x, y))
            pointer(sequence, *coords)

        app.background_button.invoke()
        assert app.current_stage == "ferida"
        app.voltar_atras_button.invoke()
        assert app.current_stage == "background"
        app.background_button.invoke()
        annotation_pointer("<Button-1>", 220, 150)
        for x, y in ((250, 180), (700, 190), (470, 560)):
            annotation_pointer("<B1-Motion>", x, y)
        annotation_pointer("<ButtonRelease-1>", 470, 560)
        initial = app.roi_ferida.copy()
        assert len(initial) == 6
        app.vertex_edit_button.invoke()
        annotation_pointer("<Button-1>", *initial[:2])
        annotation_pointer("<B1-Motion>", 280, 210)
        annotation_pointer("<ButtonRelease-1>", 280, 210)
        moved = app.roi_ferida.copy()
        assert moved != initial
        app.undo_roi_button.invoke()
        assert app.roi_ferida == initial
        app.redo_roi_button.invoke()
        assert app.roi_ferida == moved
        app.zoom_in_button.invoke()
        assert app.image_transform.zoom > 1
        pan_x, pan_y = app.image_transform.pan
        for event, point in (
            ("<Button-2>", (250, 250)),
            ("<B2-Motion>", (310, 280)),
            ("<ButtonRelease-2>", (310, 280)),
        ):
            pointer(event, *point)
        assert app.image_transform.pan == pytest.approx((pan_x + 60, pan_y + 30))
        app.fit_image_button.invoke()
        for button, stage in (
            (app.ferida_button, "necrotico"),
            (app.necrotico_button, "infetado"),
            (app.infetado_button, "sao"),
        ):
            button.invoke()
            assert app.current_stage == stage
        app.sao_button.invoke()
        root.update()
        scale = app._anatomical_scale
        app.regiao_canvas.event_generate("<Button-1>", x=round(65 * scale), y=round(40 * scale))
        assert app.num_click["Ombro direito"][0] == 1
        for entry, value in (
            (app.data_entry, "04/12/2026"),
            (app.hora_entry, "10:30"),
            (app.idade_entry, "45"),
            (app.id_ferida_entry, "SINT-1"),
        ):
            entry.insert(0, value)
        for choice, value in (
            (app.sexo_combobox, "Feminino"),
            (app.tipo_entry, "Pressão"),
            (app.aposito_combobox, "Mel"),
            (app.momento_captura_combobox, "Antes da limpeza"),
            (app.desbridamento_combobox, "Não"),
            (app.tempo_ferida_combobox, "Desconhecido"),
        ):
            choice.set(value)
        app.comentario_text.insert("1.0", "Comentário de validação sintética.")
        for control in (app.submeter_button, app.comentario_text, app.regiao_canvas):
            assert control.winfo_viewable()
            assert control.winfo_height() > 10
            assert control.winfo_rootx() + control.winfo_width() <= (
                root.winfo_rootx() + root.winfo_width()
            )
            assert control.winfo_rooty() + control.winfo_height() <= (
                root.winfo_rooty() + root.winfo_height()
            )
        _capture(root, "formulario")
        record = app._active_record_path
        mask = app._active_mask_path
        app.submeter_button.invoke()
        assert app._pending_mask_submission is not None
        _pump_until(root, lambda: app._pending_mask_submission is None)
        saved = JsonRepository().load(record)
        assert saved["localizacao"] == ["Ombro direito"]
        assert saved["comentario"].strip() == "Comentário de validação sintética."
        assert set(ROI_JSON_KEYS.values()) <= saved.keys()
        assert saved[ROI_JSON_KEYS["wound"]] == moved
        with Image.open(mask) as image:
            assert image.size == (640, 480)
            assert MASK_COLORS["wound"] in {color for _, color in image.getcolors()}
        events = [
            json.loads(line)
            for line in app.audit_service.path.read_text(encoding="utf-8").splitlines()
        ]
        assert any(
            event["operation"] == "clinical_record_submitted"
            and event["new_revision_id"] == JsonRepository.fingerprint(record)
            for event in events
        )
        assert AuditService(app.audit_service.path).verify() == len(events)

        restored = []
        dialog = BackupManagerDialog(
            root, record, mask, auth, login.result, app.audit_service, lambda: restored.append(True)
        )
        dialog.create_backup()
        dialog.refresh()
        root.update()
        _capture(dialog.window, "copias")
        revision_item = dialog.table.get_children()[0]
        JsonRepository().save(record, {"comentario": "Revisão sintética posterior."})
        dialog.table.selection_set(revision_item)
        dialog.restore_selected()
        assert restored == [True]
        assert JsonRepository().load(record) == saved
        app.request_close()
        app = None
        assert not callback_errors, callback_errors
        root = tk.Tk()
        session = auth.authenticate("administracao", password)
        app = MainWindow(root, auth, session)
        root.update()
        app._gallery_thumbnail_buttons["sintetica.png"].invoke()
        root.update()
        assert app.roi_ferida == moved
        assert JsonRepository().load(app._active_record_path) == saved
        app.reopen("sintetica.png")
        root.update()
        assert app._active_photo_paths is None
        assert app.comentario_text.get("1.0", "end").strip() == saved["comentario"].strip()
        assert not app._has_unsaved_changes()
        mask_content = mask.read_bytes()
        with Image.new("RGB", (1920, 1080), "#6b737a") as replacement:
            replacement.save(dataset / "sintetica.png")
        app.regen_comentar()
        root.update()
        assert "sintetica.png" in app._gallery_ambiguous_photos
        app._gallery_thumbnail_buttons["sintetica.png"].invoke()
        conflict = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel))
        _capture(conflict, "reassociacao")
        create = next(
            widget
            for frame in conflict.winfo_children()
            for widget in frame.winfo_children()
            if widget.winfo_class() == "TButton"
            and widget.cget("text") == "Criar registo independente"
        )
        create.invoke()
        root.update()
        assert app._gallery_photo_paths["sintetica.png"].record != record
        assert JsonRepository().load(record) == saved
        assert mask.read_bytes() == mask_content
        card = app.gallery_cards[0]
        restore = next(
            widget
            for widget in card.winfo_children()
            if widget.winfo_class() == "TButton"
            and widget.cget("text") == "Restaurar associação anterior"
        )
        restore.invoke()
        assert "sintetica.png" in app._gallery_ambiguous_photos
        app.request_close()
        app = None
    finally:
        if app is not None:
            app._shutdown_thumbnail_executor()
            app._mask_worker.shutdown()
        try:
            root.destroy()
        except tk.TclError:
            pass
