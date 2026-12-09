import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ComentarioEspecialista import MainWindow
from security.auth_service import (
    AuthenticationError,
    AuthorizationError,
    Permission,
    Role,
)


class AuthenticationIntegrationTests(unittest.TestCase):
    def test_record_write_entry_point_rejects_expired_session(self):
        window = MainWindow.__new__(MainWindow)
        window.window = Mock()
        window.auth_service = Mock()
        window.auth_session = object()
        window.auth_service.require.side_effect = AuthorizationError("expired")

        with patch("ComentarioEspecialista.messagebox.showwarning"):
            with self.assertRaises(AuthorizationError):
                window.guardar_em_json({}, {})

        window.auth_service.require.assert_called_once_with(
            window.auth_session,
            Permission.EDIT_ANNOTATIONS,
        )

    def test_reviewer_fields_and_annotation_actions_are_read_only(self):
        window = MainWindow.__new__(MainWindow)
        window.auth_session = SimpleNamespace(role=Role.REVIEWER)
        editable_fields = (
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
            "submeter_button",
            "clean_button",
            "voltar_atras_button",
            "undo_roi_button",
            "redo_roi_button",
            "vertex_edit_button",
            "insert_vertex_button",
            "delete_vertex_button",
        )
        widgets = {name: Mock() for name in editable_fields}
        for name, widget in widgets.items():
            setattr(window, name, widget)

        window._apply_read_only_form()

        for widget in widgets.values():
            widget.configure.assert_called_once_with(state="disabled")

    @patch("ComentarioEspecialista.messagebox.showwarning")
    def test_gui_permission_guard_surfaces_authorization_failure(self, warning):
        window = MainWindow.__new__(MainWindow)
        window.window = Mock()
        window.auth_service = Mock()
        window.auth_session = object()
        window.auth_service.require.side_effect = AuthenticationError("store unavailable")

        allowed = window._require_permission(Permission.VIEW_RECORDS)

        self.assertFalse(allowed)
        warning.assert_called_once()


if __name__ == "__main__":
    unittest.main()
