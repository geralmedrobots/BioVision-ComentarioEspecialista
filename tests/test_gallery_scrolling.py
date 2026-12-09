import queue
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from ComentarioEspecialista import MainWindow


class GalleryScrollingTests(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow.__new__(MainWindow)
        self.window.gallery_canvas = Mock()
        self.window._thumbnail_jobs = {}

    def test_mouse_wheel_scrolls_up_and_down_on_windows(self):
        down = SimpleNamespace(num=0, keysym="??", delta=-120)
        up = SimpleNamespace(num=0, keysym="??", delta=120)

        self.assertEqual(self.window._on_gallery_mousewheel(down), "break")
        self.assertEqual(self.window._on_gallery_mousewheel(up), "break")
        self.window.gallery_canvas.yview_scroll.assert_any_call(1, "units")
        self.window.gallery_canvas.yview_scroll.assert_any_call(-1, "units")

    def test_page_home_and_end_keys_navigate_the_gallery(self):
        for key in ("Prior", "Next", "Home", "End"):
            event = SimpleNamespace(num=0, keysym=key, delta=0)
            self.assertEqual(self.window._on_gallery_mousewheel(event), "break")

        self.window.gallery_canvas.yview_scroll.assert_any_call(-1, "pages")
        self.window.gallery_canvas.yview_scroll.assert_any_call(1, "pages")
        self.window.gallery_canvas.yview_moveto.assert_any_call(0)
        self.window.gallery_canvas.yview_moveto.assert_any_call(1)

    def test_unknown_event_does_not_consume_input(self):
        event = SimpleNamespace(num=0, keysym="??", delta=0)
        self.assertIsNone(self.window._on_gallery_mousewheel(event))

    def test_drag_scrolls_gallery_and_does_not_activate_card(self):
        self.window.gallery_canvas.yview.return_value = (0.25, 0.5)
        self.window.gallery_canvas.bbox.return_value = (0, 0, 500, 2000)
        self.window.gallery_canvas.winfo_height.return_value = 500
        self.window._on_gallery_pointer_press(SimpleNamespace(y_root=300))

        self.assertEqual(
            self.window._on_gallery_pointer_motion(SimpleNamespace(y_root=200)),
            "break",
        )
        self.window.gallery_canvas.yview_moveto.assert_called_once_with(0.25 + 100 / 1500)
        self.assertEqual(
            self.window._on_gallery_pointer_release(SimpleNamespace()),
            "break",
        )

    def test_tap_without_drag_preserves_card_click(self):
        self.window.gallery_canvas.yview.return_value = (0.0, 0.5)
        self.window._on_gallery_pointer_press(SimpleNamespace(y_root=100))
        self.assertIsNone(self.window._on_gallery_pointer_release(SimpleNamespace()))

    def test_gallery_cards_reflow_to_available_width(self):
        self.window.gallery_cards_frame = Mock()
        self.window.gallery_cards_frame.winfo_width.return_value = 232
        self.window.window = Mock()
        cards = [Mock() for _ in range(3)]
        for card in cards:
            card.winfo_reqwidth.return_value = 100
        self.window.gallery_cards = cards
        self.window._gallery_column_count = 0

        self.window._layout_gallery_cards()

        cards[0].grid_configure.assert_called_once_with(row=0, column=0, sticky="nsew")
        cards[1].grid_configure.assert_called_once_with(row=0, column=1, sticky="nsew")
        cards[2].grid_configure.assert_called_once_with(row=1, column=0, sticky="nsew")
        self.assertEqual(self.window._gallery_column_count, 2)

        self.window.gallery_cards_frame.winfo_width.return_value = 116
        self.window._layout_gallery_cards()

        self.assertEqual(self.window._gallery_column_count, 1)
        cards[1].grid_configure.assert_called_with(row=1, column=0, sticky="nsew")

    def test_gallery_loads_thumbnails_in_bounded_batches(self):
        self.window._gallery_generation = 2
        self.window._gallery_load_pending = False
        self.window._gallery_next_index = 0
        self.window._gallery_batch_size = 2
        self.window._gallery_photo_names = ["a.png", "b.png", "c.png"]
        self.window._create_gallery_card = Mock()
        self.window._layout_gallery_cards = Mock()
        self.window.gallery_canvas = Mock()

        self.window._load_gallery_batch(2)

        self.assertEqual(self.window._gallery_next_index, 2)
        self.assertEqual(self.window._create_gallery_card.call_count, 2)
        self.window._create_gallery_card.assert_any_call("a.png")
        self.window._create_gallery_card.assert_any_call("b.png")
        self.window.gallery_canvas.configure.assert_called_once_with(
            scrollregion=self.window.gallery_canvas.bbox.return_value
        )

    def test_gallery_scroll_schedules_more_thumbnails_near_the_end(self):
        self.window._gallery_next_index = 4
        self.window._gallery_photo_names = ["a.png"] * 8
        self.window._gallery_load_pending = False
        self.window._gallery_generation = 3
        self.window.gallery_scrollbar = Mock()
        self.window.gallery_canvas = Mock()
        self.window.window = Mock()

        self.window._on_gallery_scroll("0.5", "0.9")

        self.window.gallery_scrollbar.set.assert_called_once_with("0.5", "0.9")
        self.window.window.after_idle.assert_called_once()
        self.assertTrue(self.window._gallery_load_pending)

    def test_thumbnail_results_update_widgets_only_when_drained(self):
        self.window._gallery_generation = 3
        self.window._thumbnail_results = queue.Queue()
        self.window._thumbnail_results.put((3, "photo.png", Image.new("RGB", (20, 10))))
        self.window._gallery_thumbnail_pending = 1
        self.window._gallery_thumbnail_poll_scheduled = True
        self.window._gallery_thumbnail_buttons = {"photo.png": Mock()}
        self.window._gallery_thumbnail_statuses = {"photo.png": "Nova anotação"}
        self.window.gallery_images = []
        photo = Mock()

        with patch("ComentarioEspecialista.ImageTk.PhotoImage", return_value=photo):
            self.window._drain_gallery_thumbnail_results(3)

        self.window._gallery_thumbnail_buttons["photo.png"].configure.assert_called_once_with(
            image=photo
        )
        self.assertIs(self.window._gallery_thumbnail_buttons["photo.png"].image, photo)
        self.assertEqual(self.window._gallery_thumbnail_pending, 0)
        self.assertEqual(self.window.gallery_images, [photo])

    def test_stale_thumbnail_results_are_ignored_and_failed_images_are_reported(self):
        self.window._gallery_generation = 4
        self.window._thumbnail_results = queue.Queue()
        self.window._thumbnail_results.put((3, "old.png", Image.new("RGB", (20, 10))))
        self.window._thumbnail_results.put((4, "broken.png", None))
        self.window._gallery_thumbnail_pending = 1
        self.window._gallery_thumbnail_poll_scheduled = False
        self.window._gallery_thumbnail_buttons = {"broken.png": Mock()}
        self.window._gallery_thumbnail_statuses = {"broken.png": "Nova anotação"}
        self.window.gallery_images = []
        self.window.window = Mock()

        self.window._drain_gallery_thumbnail_results(4)

        self.window._gallery_thumbnail_buttons["broken.png"].configure.assert_called_once_with(
            text="broken.png\nImagem indisponível"
        )
        self.assertEqual(self.window._gallery_thumbnail_pending, 0)
        self.assertEqual(self.window.gallery_images, [])

    def test_worker_drops_thumbnail_completed_for_an_old_gallery(self):
        self.window._gallery_generation = 5
        self.window._thumbnail_results = queue.Queue()
        completed = Future()
        completed.set_result(Image.new("RGB", (20, 10)))

        self.window._publish_gallery_thumbnail(4, "old.png", completed)

        self.assertTrue(self.window._thumbnail_results.empty())

    def test_leaving_gallery_cancels_pending_thumbnail_jobs(self):
        queued, running = Future(), Future()
        running.set_running_or_notify_cancel()
        self.window._thumbnail_jobs = {"queued.png": queued, "running.png": running}
        self.window._thumbnail_results = queue.Queue()
        self.window._thumbnail_results.put((1, "old.png", None))

        self.window._discard_gallery_thumbnail_results()

        self.assertTrue(queued.cancelled())
        self.assertTrue(running.running())
        self.assertFalse(self.window._thumbnail_jobs)
        self.assertTrue(self.window._thumbnail_results.empty())


if __name__ == "__main__":
    unittest.main()
