"""Regras de renovação e fecho da sessão sem iniciar o ciclo de eventos Tk."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from ComentarioEspecialista import MainWindow
from core.application_state import ApplicationState
from security.auth_service import AuthenticationError, AuthorizationError


@pytest.fixture
def desktop():
    app = MainWindow.__new__(MainWindow)
    app.window = Mock()
    app.application_state = ApplicationState()
    app.auth_service = Mock()
    app.auth_session = SimpleNamespace(username="especialista", expires_at=150.0)
    app._session_check_id = "agendamento"
    app._record_audit_event = Mock()
    app._shutdown_thumbnail_executor = Mock()
    app._pending_mask_submission = None
    app._ask_unsaved_action = Mock(return_value="discard")
    app.enter_data = Mock()
    app._require_permission = Mock(return_value=True)
    return app


def test_active_session_reschedules_before_expiry(desktop):
    with patch("controllers.session_controller.time.monotonic", return_value=147.0):
        desktop._check_session_expiry()
    desktop.window.after_cancel.assert_called_once_with("agendamento")
    desktop.window.after.assert_called_once_with(3000, desktop._check_session_expiry)
    desktop.window.withdraw.assert_not_called()


@pytest.mark.parametrize("failure_point", ["account_store", "login", "ledger"])
def test_session_remains_closed_if_renewal_cannot_be_confirmed(desktop, failure_point):
    desktop.auth_service.require.side_effect = AuthorizationError()
    replacement = SimpleNamespace(username="ESPECIALISTA")
    with (
        patch("controllers.session_controller.LoginDialog") as login,
        patch("controllers.session_controller.messagebox.showerror") as warning,
    ):
        login.return_value.show.return_value = replacement
        if failure_point == "account_store":
            desktop.auth_service.require.side_effect = AuthenticationError("Base indisponível.")
        elif failure_point == "login":
            login.side_effect = OSError("Diálogo indisponível.")
        else:
            desktop._record_audit_event.side_effect = OSError("Auditoria indisponível.")
        desktop._check_session_expiry()

    warning.assert_called_once()
    desktop.auth_service.logout.assert_called_once()
    desktop._shutdown_thumbnail_executor.assert_called_once()
    desktop.window.destroy.assert_called_once()
    desktop.window.deiconify.assert_not_called()


@pytest.mark.parametrize("username", [None, "outra-conta"])
def test_cancelled_or_different_account_keeps_clinical_context_hidden(desktop, username):
    original = desktop.auth_session
    desktop.auth_service.require.side_effect = AuthorizationError()
    replacement = None if username is None else SimpleNamespace(username=username)
    with (
        patch("controllers.session_controller.LoginDialog") as login,
        patch("controllers.session_controller.messagebox.showwarning") as warning,
    ):
        login.return_value.show.return_value = replacement
        desktop._check_session_expiry()
    assert desktop.auth_session is original
    desktop.window.withdraw.assert_called_once()
    desktop.window.deiconify.assert_not_called()
    desktop.window.after.assert_called_once_with(30_000, desktop._check_session_expiry)
    if replacement is not None:
        desktop.auth_service.logout.assert_called_once_with(replacement)
        warning.assert_called_once()


@pytest.mark.parametrize("reason", ["pending", "cancel", "save"])
def test_close_defers_while_clinical_work_is_unconfirmed(desktop, reason):
    if reason == "pending":
        desktop._pending_mask_submission = object()
    else:
        desktop._ask_unsaved_action.return_value = reason
        desktop.enter_data.return_value = False
    with patch("controllers.session_controller.messagebox.showinfo"):
        assert desktop.request_close() == "break"
    desktop.window.destroy.assert_not_called()
    desktop.auth_service.logout.assert_not_called()
    if reason == "save":
        desktop.enter_data.assert_called_once()


@pytest.mark.parametrize("decision", [None, True, False])
def test_backup_dialog_respects_unsaved_changes(desktop, tmp_path, decision):
    desktop._active_record_path = tmp_path / "imagem.json"
    desktop._active_mask_path = tmp_path / "imagem_mixed_roi.png"
    desktop.audit_service = Mock()
    desktop._has_unsaved_changes = Mock(return_value=True)
    with (
        patch("controllers.session_controller.messagebox.askyesnocancel", return_value=decision),
        patch("controllers.session_controller.BackupManagerDialog") as dialog,
    ):
        desktop._open_backup_manager()
    assert desktop.enter_data.call_count == int(decision is True)
    assert dialog.call_count == int(decision is False)
    if decision is False:
        assert dialog.call_args.args[1:3] == (
            desktop._active_record_path,
            desktop._active_mask_path,
        )


@pytest.mark.parametrize("missing", ["record", "audit"])
def test_backup_manager_cannot_open_without_required_context(desktop, tmp_path, missing):
    desktop._active_record_path = tmp_path / "imagem.json"
    desktop._active_mask_path = tmp_path / "imagem_mixed_roi.png"
    desktop.audit_service = None
    if missing == "record":
        desktop._active_mask_path = None
    with (
        patch("controllers.session_controller.BackupManagerDialog") as dialog,
        patch("controllers.session_controller.messagebox.showwarning") as warn,
        patch("controllers.session_controller.messagebox.showerror") as error,
    ):
        desktop._open_backup_manager()
    dialog.assert_not_called()
    assert warn.call_count == int(missing == "record")
    assert error.call_count == int(missing == "audit")


def test_restoration_discards_stale_selection_and_revision(desktop, tmp_path):
    desktop._active_record_path = tmp_path / "imagem.json"
    desktop._active_mask_path = tmp_path / "imagem_mixed_roi.png"
    desktop._record_version = "anterior"
    desktop._saved_form_snapshot = ("anterior",)
    desktop.regen_comentar = Mock()
    desktop._on_backup_restored()
    assert desktop._active_record_path is None
    assert desktop._active_mask_path is None
    assert desktop._record_version is None
    assert desktop._saved_form_snapshot is None
    desktop.regen_comentar.assert_called_once_with()


def test_account_dialog_requires_active_audit(desktop):
    desktop.audit_service = None
    with (
        patch("controllers.session_controller.AccountManagerDialog") as dialog,
        patch("controllers.session_controller.messagebox.showerror") as error,
    ):
        desktop._open_user_manager()
        dialog.assert_not_called()
        error.assert_called_once()
        desktop.audit_service = Mock()
        desktop._open_user_manager()
        dialog.assert_called_once_with(
            desktop.window, desktop.auth_service, desktop.auth_session, desktop.audit_service
        )


@pytest.mark.parametrize("unavailable", ["permission", "folder", "integrity", "recovery", "audit"])
def test_startup_does_not_expose_records_without_validated_session_context(tmp_path, unavailable):
    session = SimpleNamespace(username="especialista")
    auth = Mock()
    root = Mock()

    def select_folder(app):
        app.path = str(tmp_path)
        return unavailable != "folder"

    with (
        patch.object(MainWindow, "_require_permission", return_value=unavailable != "permission"),
        patch.object(MainWindow, "setup_path", select_folder),
        patch.object(MainWindow, "setup_form_scene") as form,
        patch.object(
            MainWindow, "_recover_pending_transactions", return_value=unavailable != "recovery"
        ),
        patch.object(MainWindow, "_record_audit_event") as record_event,
        patch("ComentarioEspecialista.AuditService") as ledger,
        patch("ComentarioEspecialista.messagebox.showerror") as warning,
    ):
        if unavailable == "integrity":
            ledger.return_value.verify.side_effect = OSError("Trilho inválido.")
        if unavailable == "audit":
            record_event.side_effect = OSError("Não foi possível guardar a sessão.")
        MainWindow(root, auth, session)
    root.destroy.assert_called_once()
    form.assert_not_called()
    assert warning.call_count == int(unavailable in {"integrity", "audit"})
    auth.logout.assert_called_once_with(session)
