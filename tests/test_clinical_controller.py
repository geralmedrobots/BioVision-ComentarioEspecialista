"""Entradas clínicas inválidas e falhas recuperáveis no controlador."""

from unittest.mock import Mock, patch

import pytest

from ComentarioEspecialista import MainWindow
from core.application_state import ApplicationState, OperationStatus
from security.auth_service import AuthorizationError
from services.image_service import ImageIdentityConflictError
from services.json_repository import JsonRepositoryError, RecordConflictError


@pytest.fixture
def desktop():
    app = MainWindow.__new__(MainWindow)
    app.window = Mock()
    app.application_state = ApplicationState()
    app._pending_mask_submission = None
    app._require_permission = Mock(return_value=True)
    app._read_clinical_fields = Mock(
        return_value={
            "data": "04/12/2026",
            "hora": "10:30",
            "idade": "45",
            "id_ferida": "SINT-1",
            "sexo": "Feminino",
            "tipo_ferida": "Pressão",
            "tipo_aposito": "Mel",
            "momento_captura": "Antes da limpeza",
            "desbridamento": "Não",
            "tempo_ferida": "Desconhecido",
            "comentario": "",
        }
    )
    app.num_click = {"Ombro direito": [1]}
    app.unrecognized_locations = []
    app.invalid_saved_locations = False
    app.guardar_em_json = Mock()
    app._reset_form_after_submission = Mock()
    return app


@pytest.mark.parametrize("reason", ["pending", "permission", "anatomy", "validation"])
def test_invalid_submission_leaves_persistence_untouched(desktop, reason):
    if reason == "pending":
        desktop._pending_mask_submission = object()
    elif reason == "permission":
        desktop._require_permission.return_value = False
    elif reason == "anatomy":
        desktop.invalid_saved_locations = True
    else:
        desktop._read_clinical_fields.return_value["idade"] = "inválida"
    with (
        patch("controllers.clinical_controller.messagebox.showerror") as error,
        patch("controllers.clinical_controller.messagebox.showwarning") as warning,
    ):
        assert desktop.enter_data() is False
    desktop.guardar_em_json.assert_not_called()
    desktop._reset_form_after_submission.assert_not_called()
    assert (error.call_count + warning.call_count) == int(reason != "permission")


@pytest.mark.parametrize(
    ("failure", "message", "dialog"),
    [
        (
            RecordConflictError("Revisão concorrente"),
            "Registo alterado noutra instância",
            "warning",
        ),
        (
            ImageIdentityConflictError("Imagem diferente"),
            "Identidade da fotografia alterada",
            "error",
        ),
        (AuthorizationError("Sessão terminada"), "Acesso indisponível", "warning"),
        (JsonRepositoryError("Gravação interrompida"), "Falha ao guardar", "error"),
    ],
)
def test_submission_keeps_inputs_after_storage_failure(desktop, failure, message, dialog):
    desktop.guardar_em_json.side_effect = failure
    with patch(f"controllers.clinical_controller.messagebox.show{dialog}") as notify:
        assert desktop.enter_data() is False
    assert notify.call_args.args[0] == message
    desktop._reset_form_after_submission.assert_not_called()


def test_confirmed_legacy_submission_resets_form(desktop):
    assert desktop.enter_data()
    fields, polygons = desktop.guardar_em_json.call_args.args
    assert fields["localizacao"] == ["Ombro direito"]
    assert fields["idade"] == 45
    assert len(polygons) == 5
    desktop._reset_form_after_submission.assert_called_once_with()


@pytest.mark.parametrize("audit_fails", [False, True])
def test_failed_transaction_preserves_revision_and_marks_failure(desktop, tmp_path, audit_fails):
    desktop._active_record_path = tmp_path / "imagem.json"
    desktop._record_version = "revisao-anterior"
    desktop._guardar_em_json = Mock(side_effect=JsonRepositoryError("Escrita interrompida."))
    desktop._record_audit_event = Mock(side_effect=OSError() if audit_fails else None)
    with (
        patch("controllers.clinical_controller.messagebox.showwarning") as warn,
        pytest.raises(JsonRepositoryError),
    ):
        MainWindow.guardar_em_json(desktop, {}, {})
    assert desktop.application_state.transaction_status is OperationStatus.FAILED
    assert desktop.application_state.last_error == "JsonRepositoryError"
    assert desktop._record_version == "revisao-anterior"
    assert desktop._record_audit_event.call_args.kwargs["result"] == "failure"
    assert warn.call_count == int(audit_fails)
