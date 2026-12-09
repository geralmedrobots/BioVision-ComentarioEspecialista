import unittest
from unittest.mock import Mock

from ComentarioEspecialista import MainWindow
from core.application_state import ApplicationState


class UnsavedChangeTests(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow.__new__(MainWindow)
        self.window.application_state = ApplicationState()
        for attribute in (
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
        ):
            widget = Mock()
            widget.get.return_value = ""
            setattr(self.window, attribute, widget)
        self.window.comentario_text = Mock()
        self.window.comentario_text.get.return_value = ""
        self.window.roi_background = []
        self.window.roi_ferida = []
        self.window.roi_necrotico = []
        self.window.roi_infetado = []
        self.window.roi_sao = []
        self.window.num_click = {"Anatomia": [0]}
        self.window.unrecognized_locations = []

    def test_unchanged_form_does_not_trigger_a_loss_warning(self):
        self.window._saved_form_snapshot = self.window._form_snapshot()

        self.assertFalse(self.window._has_unsaved_changes())

    def test_changed_comment_roi_or_anatomy_is_detected(self):
        self.window._saved_form_snapshot = self.window._form_snapshot()
        self.window.comentario_text.get.return_value = "comentário local"

        self.assertTrue(self.window._has_unsaved_changes())

        self.window.comentario_text.get.return_value = ""
        self.window.roi_ferida.append(10)
        self.assertTrue(self.window._has_unsaved_changes())

        self.window.roi_ferida.clear()
        self.window.num_click["Anatomia"][0] = 1
        self.assertTrue(self.window._has_unsaved_changes())


if __name__ == "__main__":
    unittest.main()
