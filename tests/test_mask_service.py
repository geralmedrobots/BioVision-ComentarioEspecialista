import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from services.mask_service import (
    MASK_BACKGROUND,
    MASK_COLORS,
    VALID_MASK_COLORS,
    combine_masks,
    create_mask,
    resize_mask,
    validate_mask_file,
)


class MaskServiceTests(unittest.TestCase):
    def test_all_roi_categories_have_explicit_original_colors(self):
        polygon = [2, 2, 10, 2, 10, 10, 2, 10]
        self.assertEqual(
            set(MASK_COLORS),
            {
                "background",
                "wound",
                "necrotic",
                "infected",
                "healthy",
            },
        )
        for category, expected_color in MASK_COLORS.items():
            with self.subTest(category=category):
                mask = create_mask(category, polygon, size=(20, 12))
                self.assertEqual(mask.shape, (12, 20, 3))
                self.assertTrue(np.array_equal(mask[5, 5], expected_color))
                self.assertTrue(np.array_equal(mask[0, 0], [0, 0, 0]))

    def test_equal_coordinate_lists_are_classified_by_explicit_category(self):
        polygon = [2, 2, 10, 2, 10, 10, 2, 10]
        wound_mask = create_mask("wound", polygon, size=(20, 12))
        necrotic_mask = create_mask("necrotic", polygon, size=(20, 12))
        self.assertTrue(np.array_equal(wound_mask[5, 5], MASK_COLORS["wound"]))
        self.assertTrue(np.array_equal(necrotic_mask[5, 5], MASK_COLORS["necrotic"]))

    def test_empty_points_produce_an_empty_mask(self):
        mask = create_mask("healthy", [], size=(12, 8))
        self.assertEqual(mask.shape, (8, 12, 3))
        self.assertEqual(int(mask.sum()), 0)

    def test_unknown_category_and_invalid_mask_shapes_are_rejected(self):
        with self.assertRaises(ValueError):
            create_mask("unknown", [], size=(12, 8))
        with patch(
            "services.mask_service.validate_roi_points",
            return_value=[float("nan"), 1, 2, 1, 2, 2],
        ):
            with self.assertRaises(ValueError):
                create_mask("wound", [1, 1, 2, 1, 2, 2], size=(12, 8))
        with self.assertRaises(ValueError):
            resize_mask(np.zeros((2, 2), dtype=np.uint8))
        with self.assertRaises(ValueError):
            resize_mask(np.zeros((2, 2, 3), dtype=np.float32))
        with self.assertRaises(ValueError):
            resize_mask(np.zeros((0, 0, 3), dtype=np.uint8))

    def test_invalid_points_and_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            create_mask("wound", [1, 2, 3], size=(12, 8))
        with self.assertRaises(ValueError):
            create_mask("wound", [], size=(0, 8))

    def test_resize_mask_preserves_only_categorical_colors_at_edges(self):
        source = np.full((17, 29, 3), MASK_BACKGROUND, dtype=np.uint8)
        source[:, 14:, :] = MASK_COLORS["wound"]
        source[8:, 14:, :] = MASK_COLORS["necrotic"]

        resized = resize_mask(source, size=(13, 11))

        self.assertEqual(resized.shape, (11, 13, 3))
        colors = {tuple(color) for color in np.unique(resized.reshape(-1, 3), axis=0)}
        self.assertTrue(colors.issubset(VALID_MASK_COLORS))
        self.assertEqual(tuple(resized[0, 0]), MASK_BACKGROUND)
        self.assertEqual(tuple(resized[1, 11]), MASK_COLORS["wound"])
        self.assertEqual(tuple(resized[-1, -1]), MASK_COLORS["necrotic"])

    def test_resize_mask_rejects_intermediate_colors_and_bad_dimensions(self):
        invalid = np.zeros((2, 2, 3), dtype=np.uint8)
        invalid[0, 0] = (1, 2, 3)
        with self.assertRaises(ValueError):
            resize_mask(invalid)
        with self.assertRaises(ValueError):
            resize_mask(np.zeros((2, 2, 3), dtype=np.uint8), size=(0, 2))

    def test_combine_masks_preserves_historical_overlap_priority(self):
        masks = {category: np.zeros((10, 10, 3), dtype=np.uint8) for category in MASK_COLORS}
        masks["background"][2:8, 2:8] = MASK_COLORS["background"]
        masks["wound"][3:9, 3:9] = MASK_COLORS["wound"]
        masks["necrotic"][4:8, 4:8] = MASK_COLORS["necrotic"]
        masks["infected"][5:7, 5:7] = MASK_COLORS["infected"]
        masks["healthy"][6:8, 6:8] = MASK_COLORS["healthy"]

        combined = combine_masks(masks)

        self.assertTrue(np.array_equal(combined[2, 2], MASK_COLORS["background"]))
        self.assertTrue(np.array_equal(combined[3, 3], MASK_COLORS["wound"]))
        self.assertTrue(np.array_equal(combined[4, 4], MASK_COLORS["necrotic"]))
        self.assertTrue(np.array_equal(combined[5, 5], MASK_COLORS["infected"]))
        self.assertTrue(np.array_equal(combined[6, 6], MASK_COLORS["healthy"]))
        resized = resize_mask(combined, size=(7, 9))
        colors = {tuple(color) for color in np.unique(resized.reshape(-1, 3), axis=0)}
        self.assertTrue(colors.issubset(VALID_MASK_COLORS))

    def test_combine_masks_rejects_wrong_category_color(self):
        wrong_color = np.zeros((2, 2, 3), dtype=np.uint8)
        wrong_color[0, 0] = MASK_COLORS["wound"]
        with self.assertRaises(ValueError):
            combine_masks({"background": wrong_color})

    def test_combine_masks_rejects_missing_background_and_incompatible_categories(self):
        with self.assertRaises(ValueError):
            combine_masks({})

        with self.assertRaises(ValueError):
            combine_masks({"background": np.zeros((2, 2), dtype=np.uint8)})

        background = np.zeros((2, 2, 3), dtype=np.uint8)
        with self.assertRaises(ValueError):
            combine_masks(
                {
                    "background": background,
                    "wound": np.zeros((3, 2, 3), dtype=np.uint8),
                }
            )
        with self.assertRaises(ValueError):
            combine_masks(
                {
                    "background": background,
                    "healthy": np.full(
                        (2, 2, 3),
                        MASK_COLORS["wound"],
                        dtype=np.uint8,
                    ),
                }
            )

    def test_validate_mask_file_accepts_only_valid_rgb_png(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mask.png"
            Image.new("RGB", (640, 480), MASK_COLORS["wound"]).save(path)

            validate_mask_file(path)

    def test_validate_mask_file_rejects_bad_format_size_colors_and_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mask.png"
            Image.new("RGB", (10, 10), MASK_BACKGROUND).save(path)
            with self.assertRaises(ValueError):
                validate_mask_file(path)

    def test_validate_mask_file_rejects_excessive_number_of_colors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "many-colors.png"
            pixels = np.arange(640 * 480 * 3, dtype=np.uint8).reshape((480, 640, 3))
            Image.fromarray(pixels).save(path)

            with self.assertRaises(ValueError):
                validate_mask_file(path)

            Image.new("RGB", (640, 480), (1, 2, 3)).save(path)
            with self.assertRaises(ValueError):
                validate_mask_file(path)

            Image.new("RGB", (640, 480), MASK_BACKGROUND).save(path, format="BMP")
            with self.assertRaises(ValueError):
                validate_mask_file(path)

            path.write_bytes(b"not an image")
            with self.assertRaises(ValueError):
                validate_mask_file(path)


if __name__ == "__main__":
    unittest.main()
