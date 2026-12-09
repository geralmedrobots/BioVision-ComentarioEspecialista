import unittest

from services.polygon_editor import delete_vertex, insert_vertex, move_vertex, nearest_vertex


class PolygonEditorTests(unittest.TestCase):
    def setUp(self):
        self.polygon = [10, 10, 110, 10, 110, 110, 10, 110]

    def test_selects_nearest_vertex_within_tolerance(self):
        self.assertEqual(nearest_vertex(self.polygon, (14, 14)), 0)
        self.assertIsNone(nearest_vertex(self.polygon, (50, 50)))

    def test_moves_vertex_without_changing_legacy_coordinate_shape(self):
        moved = move_vertex(self.polygon, 1, (120, 25))
        self.assertEqual(moved, [10, 10, 120, 25, 110, 110, 10, 110])
        self.assertEqual(len(moved), len(self.polygon))
        self.assertEqual(self.polygon[2:4], [110, 10])

    def test_inserts_vertex_at_nearest_edge_including_closing_edge(self):
        inserted = insert_vertex(self.polygon, (60, 10))
        self.assertEqual(inserted, [10, 10, 60, 10, 110, 10, 110, 110, 10, 110])

        closing_edge = insert_vertex(self.polygon, (10, 60))
        self.assertEqual(closing_edge[-2:], [10, 60])
        self.assertEqual(len(closing_edge), len(self.polygon) + 2)

    def test_rejects_vertex_insertion_far_from_polygon(self):
        with self.assertRaisesRegex(ValueError, "junto a uma aresta"):
            insert_vertex(self.polygon, (60, 60))

    def test_deletes_vertex_but_preserves_minimum_polygon_size(self):
        self.assertEqual(delete_vertex(self.polygon, 1), [10, 10, 110, 110, 10, 110])
        with self.assertRaisesRegex(ValueError, "pelo menos três vértices"):
            delete_vertex([10, 10, 110, 10, 110, 110], 1)

    def test_rejects_out_of_image_coordinates(self):
        with self.assertRaisesRegex(ValueError, "dentro da imagem"):
            move_vertex(self.polygon, 0, (1280, 20))
        with self.assertRaisesRegex(ValueError, "dentro da imagem"):
            nearest_vertex(self.polygon, (-1, 0))

    def test_rejects_edits_that_create_self_intersecting_polygons(self):
        with self.assertRaisesRegex(ValueError, "auto-interseção"):
            move_vertex(self.polygon, 0, (120, 60))


if __name__ == "__main__":
    unittest.main()
