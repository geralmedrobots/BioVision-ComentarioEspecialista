import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from ComentarioEspecialista import MainWindow
from controllers.roi_editor import ROIEditorMixin
from core.application_state import ApplicationState
from security.auth_service import Role
from services.coordinate_service import ImageTransform


class ImageTransformTests(unittest.TestCase):
    @staticmethod
    def _window_without_tk() -> MainWindow:
        window = MainWindow.__new__(MainWindow)
        window.application_state = ApplicationState()
        window._roi_edit_mode = False
        window._roi_insert_pending = False
        window._selected_roi_vertex = None
        window._roi_edit_error = None
        window._roi_stroke_snapshot = None
        return window

    @classmethod
    def _interactive_window(cls) -> MainWindow:
        window = cls._window_without_tk()
        window.current_stage = "ferida"
        window.image_transform = ImageTransform((1280, 720), (1280, 720))
        window.original_image = Image.new("RGB", (1280, 720), (20, 40, 60))
        window.roi_ferida = [100, 100, 200, 100, 200, 200, 100, 200]
        window.images_for_mixed_roi = {"ferida": None}
        window._roi_undo = {}
        window._roi_redo = {}
        window.roi_canvas = Mock()
        window.window = Mock()
        window.vertex_edit_button = Mock()
        window._render_roi_canvas = Mock()
        window.last_x = window.last_y = None
        window._pan_start = None
        return window

    def test_round_trip_preserves_aspect_ratio_at_multiple_resolutions(self):
        for viewport in ((1280, 720), (1920, 1080), (2560, 1440), (3840, 2160)):
            with self.subTest(viewport=viewport):
                transform = ImageTransform((4032, 3024), viewport)
                point = (1350.5, 800.25)
                displayed = transform.image_to_viewport(point)
                restored = transform.viewport_to_image(displayed)
                self.assertIsNotNone(restored)
                self.assertAlmostEqual(restored[0], point[0])
                self.assertAlmostEqual(restored[1], point[1])
                self.assertAlmostEqual(
                    transform.scale,
                    min(viewport[0] / 4032, viewport[1] / 3024),
                )

    def test_letterbox_taps_are_ignored_and_clamping_is_explicit(self):
        transform = ImageTransform((900, 1600), (800, 600))

        self.assertIsNone(transform.viewport_to_image((10, 10)))
        clamped = transform.viewport_to_image((10, 10), clamp=True)
        self.assertEqual(clamped[0], 0.0)
        self.assertGreater(clamped[1], 0.0)

    def test_zoom_and_pan_round_trip_for_pointer_coordinates(self):
        transform = ImageTransform(
            (1600, 900),
            (800, 600),
            zoom=2.0,
            pan=(35.0, -20.0),
        )
        original = (700.0, 450.0)

        displayed = transform.image_to_viewport(original)

        self.assertEqual(transform.viewport_to_image(displayed), original)

    def test_image_and_mask_coordinate_conversion_is_reversible(self):
        transform = ImageTransform((4000, 3000), (1280, 720))
        original = (1250.0, 875.0)

        mask_point = transform.image_to_mask(original, (640, 480))
        restored = transform.mask_to_image(mask_point, (640, 480))

        self.assertAlmostEqual(restored[0], original[0])
        self.assertAlmostEqual(restored[1], original[1])

    def test_legacy_annotation_coordinates_map_through_aspect_fit_and_back(self):
        transform = ImageTransform((4000, 3000), (1280, 720))
        annotation_point = (640.0, 360.0)

        viewport_point = transform.annotation_to_viewport(annotation_point)
        restored = transform.viewport_to_annotation(viewport_point)

        self.assertAlmostEqual(viewport_point[0], 640.0)
        self.assertAlmostEqual(viewport_point[1], 360.0)
        self.assertAlmostEqual(restored[0], annotation_point[0])
        self.assertAlmostEqual(restored[1], annotation_point[1])

    def test_legacy_annotation_mapping_rejects_letterbox_pointer_input(self):
        transform = ImageTransform((900, 1600), (1280, 720))

        self.assertIsNone(transform.viewport_to_annotation((10, 10)))

    def test_editor_ignores_letterbox_and_stores_legacy_canvas_coordinates(self):
        window = self._window_without_tk()
        window.image_transform = ImageTransform((900, 1600), (1280, 720))
        window.roi_canvas = Mock()
        window.last_x = window.last_y = None
        points = []
        center = window.image_transform.annotation_to_viewport((640, 360))
        next_point = window.image_transform.annotation_to_viewport((700, 400))

        window.start_draw(SimpleNamespace(x=10, y=10))
        self.assertIsNone(window.last_x)
        window.start_draw(SimpleNamespace(x=round(center[0]), y=round(center[1])))
        window.draw(SimpleNamespace(x=round(next_point[0]), y=round(next_point[1])), points)

        self.assertEqual(len(points), 2)
        self.assertAlmostEqual(points[0], 700, delta=5)
        self.assertAlmostEqual(points[1], 400, delta=5)
        window.roi_canvas.create_line.assert_called_once()

    def test_zoom_keeps_the_image_point_under_the_pointer_stationary(self):
        window = self._window_without_tk()
        window.image_transform = ImageTransform((1600, 900), (1280, 720))
        window.last_x = window.last_y = None
        window._render_roi_canvas = Mock()
        pointer = (420, 310)
        image_point = window.image_transform.viewport_to_image(pointer)

        window._zoom_roi(SimpleNamespace(x=pointer[0], y=pointer[1]), factor=1.5)

        self.assertAlmostEqual(
            window.image_transform.image_to_viewport(image_point)[0],
            pointer[0],
        )
        self.assertAlmostEqual(
            window.image_transform.image_to_viewport(image_point)[1],
            pointer[1],
        )
        window._render_roi_canvas.assert_called_once()

    def test_canvas_resize_updates_viewport_and_preserves_legacy_coordinates(self):
        point = (640.0, 360.0)
        for width, height in (
            (1280, 720),
            (1366, 768),
            (1920, 1080),
            (2560, 1440),
            (3840, 2160),
        ):
            with self.subTest(viewport=(width, height)):
                window = self._window_without_tk()
                window.image_transform = ImageTransform(
                    (1600, 900),
                    (1280, 720),
                    zoom=1.5,
                    pan=(80.0, 40.0),
                )
                window._render_roi_canvas = Mock()
                window._on_roi_canvas_resize(SimpleNamespace(width=width, height=height))

                self.assertEqual(window.image_transform.viewport_size, (width, height))
                self.assertEqual(window.image_transform.zoom, 1.5)
                self.assertAlmostEqual(window.image_transform.pan[0], 80.0 * width / 1280)
                self.assertAlmostEqual(window.image_transform.pan[1], 40.0 * height / 720)
                displayed = window.image_transform.annotation_to_viewport(point)
                restored = window.image_transform.viewport_to_annotation(displayed)
                self.assertAlmostEqual(restored[0], point[0])
                self.assertAlmostEqual(restored[1], point[1])
                if (width, height) == (1280, 720):
                    window._render_roi_canvas.assert_not_called()
                else:
                    window._render_roi_canvas.assert_called_once()

    def test_roi_stroke_can_be_undone_and_redone(self):
        window = self._window_without_tk()
        window.current_stage = "ferida"
        window.roi_ferida = [10, 20, 30, 40, 50, 60]
        window._roi_undo = {"ferida": [[]]}
        window._roi_redo = {}
        window.images_for_mixed_roi = {"ferida": None}
        window.image_transform = ImageTransform((1280, 720), (1280, 720))
        window.roi_canvas = Mock()
        window._render_roi_canvas = Mock()

        window._undo_roi()
        self.assertEqual(window.roi_ferida, [])
        window._redo_roi()

        self.assertEqual(window.roi_ferida, [10, 20, 30, 40, 50, 60])
        self.assertEqual(window.images_for_mixed_roi["ferida"].shape, (720, 1280, 3))

    def test_reviewer_session_cannot_draw_or_change_roi_history(self):
        window = self._window_without_tk()
        window.auth_session = SimpleNamespace(role=Role.REVIEWER)
        window.current_stage = "background"
        window.roi_background = [10, 10, 40, 10, 40, 40]
        window._roi_undo = {"background": [[]]}
        window._roi_redo = {}
        window.image_transform = ImageTransform((1280, 720), (1280, 720))
        window.roi_canvas = Mock()
        window.last_x = window.last_y = None
        initial = list(window.roi_background)

        window.start_draw(SimpleNamespace(x=20, y=20))
        window.draw(SimpleNamespace(x=80, y=80), window.roi_background)

        self.assertEqual(window.roi_background, initial)
        self.assertEqual(window._undo_roi(), "break")
        self.assertEqual(window._roi_undo, {"background": [[]]})

    def test_finishing_a_stroke_records_one_undo_snapshot(self):
        window = self._window_without_tk()
        window.current_stage = "background"
        window.roi_background = [10, 20, 30, 40]
        window._roi_stroke_snapshot = []
        window._roi_undo = {}
        window._roi_redo = {}

        window._finish_roi_stroke()

        self.assertEqual(window._roi_undo, {"background": [[]]})
        self.assertIsNone(window._roi_stroke_snapshot)

    def test_vertex_drag_is_saved_as_one_undoable_roi_edit(self):
        window = self._window_without_tk()
        window.current_stage = "ferida"
        window.roi_ferida = [100, 100, 200, 100, 200, 200, 100, 200]
        window._roi_undo = {}
        window._roi_redo = {}
        window._roi_stroke_snapshot = None
        window._roi_edit_error = None
        window._selected_roi_vertex = None
        window.image_transform = ImageTransform((1280, 720), (1280, 720))
        window.roi_canvas = Mock()
        window.images_for_mixed_roi = {"ferida": None}
        window._render_roi_canvas = Mock()
        window._roi_edit_mode = True

        window.start_draw(SimpleNamespace(x=100, y=100))
        window.draw(SimpleNamespace(x=120, y=120), window.roi_ferida)
        window._finish_roi_stroke()

        self.assertEqual(window.roi_ferida[:2], [120, 120])
        self.assertEqual(len(window._roi_undo["ferida"]), 1)
        window._undo_roi()
        self.assertEqual(window.roi_ferida[:2], [100, 100])
        window._redo_roi()
        self.assertEqual(window.roi_ferida[:2], [120, 120])

    def test_vertex_insertion_and_deletion_use_roi_history(self):
        window = self._window_without_tk()
        window.current_stage = "ferida"
        original = [100, 100, 200, 100, 200, 200, 100, 200]
        window.roi_ferida = list(original)
        window._roi_undo = {}
        window._roi_redo = {}
        window.image_transform = ImageTransform((1280, 720), (1280, 720))
        window.roi_canvas = Mock()
        window.window = Mock()
        window.images_for_mixed_roi = {"ferida": None}
        window._render_roi_canvas = Mock()
        window._roi_edit_mode = True
        window._roi_insert_pending = True

        window.start_draw(SimpleNamespace(x=150, y=100))
        self.assertEqual(window.roi_ferida[2:4], [150, 100])
        self.assertEqual(len(window.roi_ferida), len(original) + 2)

        window._delete_selected_vertex()
        self.assertEqual(window.roi_ferida, original)
        window._undo_roi()
        self.assertEqual(len(window.roi_ferida), len(original) + 2)
        window._redo_roi()
        self.assertEqual(window.roi_ferida, original)

    def test_zoom_bounds_fit_wheel_and_missing_transform(self):
        window = self._interactive_window()
        window.image_transform = None
        self.assertEqual(window._zoom_roi(), "break")
        self.assertEqual(window._zoom_roi_wheel(SimpleNamespace(delta=0, num=0)), "break")
        self.assertEqual(window._fit_roi_view(), "break")
        window._on_roi_canvas_resize(SimpleNamespace(width=800, height=600))
        window._render_roi_canvas.assert_not_called()

        window.image_transform = ImageTransform((1280, 720), (800, 600), zoom=4.0)
        self.assertEqual(window._zoom_roi(factor=1.5), "break")
        self.assertEqual(window.image_transform.zoom, 4.0)
        window.image_transform = ImageTransform((1280, 720), (800, 600), zoom=0.5)
        self.assertEqual(window._zoom_roi(factor=0.5), "break")
        self.assertEqual(window.image_transform.zoom, 0.5)
        self.assertEqual(window._zoom_roi_wheel(SimpleNamespace(delta=0, num=0)), "break")

    def test_pan_moves_view_and_fit_resets_view_state(self):
        window = self._interactive_window()
        window.image_transform = ImageTransform(
            (1280, 720),
            (800, 600),
            zoom=2.0,
            pan=(5.0, 10.0),
        )

        window._start_roi_pan(SimpleNamespace(x=20, y=30))
        window._move_roi_pan(SimpleNamespace(x=50, y=80))
        self.assertEqual(window.image_transform.pan, (35.0, 60.0))
        window._end_roi_pan(None)
        self.assertIsNone(window._pan_start)
        window._fit_roi_view()
        self.assertEqual(window.image_transform.zoom, 1.0)
        self.assertEqual(window.image_transform.pan, (0.0, 0.0))
        window._render_roi_canvas.assert_called()

    def test_resize_ignores_invalid_and_unchanged_dimensions(self):
        window = self._interactive_window()
        transform = window.image_transform
        window._on_roi_canvas_resize(SimpleNamespace(width=1, height=600))
        window._on_roi_canvas_resize(SimpleNamespace(width=1280, height=720))
        self.assertIs(window.image_transform, transform)
        window._render_roi_canvas.assert_not_called()

    def test_canvas_render_draws_polygon_and_selected_vertex(self):
        window = self._interactive_window()
        window._roi_edit_mode = True
        window._selected_roi_vertex = 1
        with patch("controllers.roi_editor.ImageTk.PhotoImage", return_value="photo"):
            ROIEditorMixin._render_roi_canvas(window)

        window.roi_canvas.delete.assert_called_once_with("all")
        window.roi_canvas.create_image.assert_called_once()
        self.assertEqual(window.roi_canvas.create_line.call_count, 3)
        self.assertEqual(window.roi_canvas.create_oval.call_count, 4)
        self.assertEqual(window.roi_canvas.image, "photo")

    def test_category_helpers_map_all_five_roi_categories(self):
        window = self._interactive_window()
        categories = {
            "background": "roi_background",
            "ferida": "roi_ferida",
            "necrotico": "roi_necrotico",
            "infetado": "roi_infetado",
            "sao": "roi_sao",
        }
        for category, attribute in categories.items():
            with self.subTest(category=category):
                window.current_stage = category
                window._set_active_roi_points([10, 10, 20, 10, 20, 20])
                self.assertEqual(window._active_roi_points(), [10, 10, 20, 10, 20, 20])
                self.assertEqual(getattr(window, attribute), window._active_roi_points())

        window.application_state.active_roi_category = "unknown"
        self.assertEqual(window._active_roi_points(), [])
        with self.assertRaises(ValueError):
            window._set_active_roi_points([])

    def test_edit_mode_toggle_and_insert_request_respect_reviewer_access(self):
        window = self._interactive_window()
        window._toggle_roi_edit_mode()
        self.assertTrue(window._roi_edit_mode)
        self.assertEqual(
            window.vertex_edit_button.configure.call_args.kwargs["text"],
            "Concluir edição",
        )
        window._request_vertex_insertion()
        self.assertTrue(window._roi_insert_pending)
        window._toggle_roi_edit_mode()
        self.assertFalse(window._roi_edit_mode)
        self.assertFalse(window._roi_insert_pending)

        reviewer = self._interactive_window()
        reviewer.auth_session = SimpleNamespace(role=Role.REVIEWER)
        reviewer._toggle_roi_edit_mode()
        reviewer._request_vertex_insertion()
        self.assertFalse(reviewer._roi_edit_mode)
        self.assertFalse(reviewer._roi_insert_pending)

    def test_vertex_delete_reports_missing_selection_and_invalid_geometry(self):
        window = self._interactive_window()
        with patch("controllers.roi_editor.messagebox.showinfo") as showinfo:
            window._delete_selected_vertex()
        showinfo.assert_called_once()

        window._selected_roi_vertex = 0
        window.roi_ferida = [100, 100, 200, 100, 200, 200]
        with patch("controllers.roi_editor.messagebox.showwarning") as showwarning:
            window._delete_selected_vertex()
        showwarning.assert_called_once()
        self.assertEqual(len(window.roi_ferida), 6)

    def test_mask_refresh_handles_invalid_empty_and_unknown_roi_states(self):
        window = self._interactive_window()
        with patch("controllers.roi_editor.messagebox.showwarning") as showwarning:
            self.assertFalse(window._refresh_active_roi_mask([10, 10]))
        showwarning.assert_called_once()

        self.assertTrue(window._refresh_active_roi_mask([]))
        self.assertEqual(window.images_for_mixed_roi["ferida"].shape, (720, 1280, 3))
        window.application_state.active_roi_category = "unknown"
        self.assertTrue(window._refresh_active_roi_mask([]))

    def test_draw_insert_and_vertex_selection_handle_invalid_clicks(self):
        window = self._interactive_window()
        window.image_transform = ImageTransform((900, 1600), (1280, 720))
        window.start_draw(SimpleNamespace(x=10, y=10))
        self.assertIsNone(window.last_x)
        window.image_transform = ImageTransform((1280, 720), (1280, 720))
        window._roi_edit_mode = True
        window._roi_insert_pending = True
        with patch("controllers.roi_editor.messagebox.showwarning") as showwarning:
            window.start_draw(SimpleNamespace(x=400, y=400))
        showwarning.assert_called_once()
        self.assertFalse(window._roi_insert_pending)

        window._roi_insert_pending = False
        window.start_draw(SimpleNamespace(x=100, y=100))
        self.assertEqual(window._selected_roi_vertex, 0)
        window.start_draw(SimpleNamespace(x=500, y=500))
        self.assertIsNone(window._selected_roi_vertex)
        self.assertIsNone(window._roi_stroke_snapshot)

    def test_invalid_vertex_drag_is_rejected_and_reports_on_stroke_finish(self):
        window = self._interactive_window()
        window._roi_edit_mode = True
        window._selected_roi_vertex = 0
        window._roi_stroke_snapshot = list(window.roi_ferida)
        window.draw(SimpleNamespace(x=200, y=200), window.roi_ferida)
        self.assertIsNotNone(window._roi_edit_error)
        with patch("controllers.roi_editor.messagebox.showwarning") as showwarning:
            window._finish_roi_stroke()
        showwarning.assert_called_once()
        self.assertEqual(window.roi_ferida, [100, 100, 200, 100, 200, 200, 100, 200])

    def test_changing_roi_category_renders_the_current_transformed_view(self):
        window = self._window_without_tk()
        window.roi_stringvar = Mock()
        window.roi_canvas = Mock()
        window.roi_ferida = []
        window.roi_necrotico = []
        window.current_stage = "ferida"
        window.ferida_button = Mock()
        window.necrotico_button = Mock()
        window.image_tk = object()
        window._render_roi_canvas = Mock()

        window.mostrar_necrotico()

        self.assertEqual(window.current_stage, "necrotico")
        window._render_roi_canvas.assert_called_once()
        window.roi_canvas.create_image.assert_not_called()

    def test_invalid_sizes_and_zoom_are_rejected(self):
        with self.assertRaises(ValueError):
            ImageTransform((0, 10), (100, 100))
        with self.assertRaises(ValueError):
            ImageTransform((10, 10), (100, 100), zoom=0)

    def test_mask_and_legacy_annotation_reject_invalid_dimensions(self):
        transform = ImageTransform((100, 100), (100, 100))
        for operation in (
            lambda: transform.image_to_mask((10, 10), (0, 10)),
            lambda: transform.mask_to_image((10, 10), (10, 0)),
            lambda: transform.annotation_to_viewport((10, 10), (0, 100)),
            lambda: transform.viewport_to_annotation((10, 10), (100, 0)),
        ):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                operation()


if __name__ == "__main__":
    unittest.main()
