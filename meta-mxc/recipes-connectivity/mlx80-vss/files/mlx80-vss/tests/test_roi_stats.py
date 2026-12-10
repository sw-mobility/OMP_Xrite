"""사각형 검증과 통계의 계산 결과를 손으로 확인한 값과 대조합니다."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from roi_stats import compute_stats, roi_indices, validate_roi


class RoiTests(unittest.TestCase):
    def test_rectangle_pixel_centers(self):
        corners = [[0, 0], [2, 0], [2, 2], [0, 2]]
        self.assertEqual(roi_indices(corners, 4, 4), (0, 1, 4, 5))
        self.assertEqual(roi_indices(list(reversed(corners)), 4, 4), (0, 1, 4, 5))

    def test_concave_polygon_is_supported(self):
        self.assertEqual(roi_indices([[0, 0], [3, 0], [1, 1], [0, 3]], 4, 4), (0, 1, 4))

    def test_centers_on_edges_are_included(self):
        self.assertEqual(roi_indices([[0, 1], [1, 0], [3, 2], [2, 3]], 4, 4),
                         (0, 1, 4, 5, 6, 9, 10))

    def test_malformed_coordinates_are_rejected(self):
        cases = [[], [[0, 0]] * 3, [[0, 0]] * 5,
                 [[0, 0], [2, 2], [0, 2], [2, 0]],
                 [[0, 0], [1, 1], [2, 2], [3, 3]],
                 [[0, 0], [2, 0], [2, 2], [2, 2]],
                 [[0, 0], [4, 0], [2, 2], [0, 2]],
                 [[-1, 0], [2, 0], [2, 2], [0, 2]],
                 [[False, 0], [2, 0], [2, 2], [0, 2]],
                 [[0.0, 0], [2, 0], [2, 2], [0, 2]],
                 [[float('nan'), 0], [2, 0], [2, 2], [0, 2]]]
        for corners in cases:
            with self.subTest(corners=corners), self.assertRaises(ValueError):
                validate_roi(corners, 4, 4)

    def test_zero_intensity_is_a_valid_measurement(self):
        scene = SimpleNamespace(rows=2, cols=2, depth_image=[10, 20, 0, 40],
                                intensity_image=[0, 2, 8, 4])
        result = compute_stats(scene, (0, 1, 2, 3))
        self.assertEqual(result['valid_pixels'], 3)
        self.assertEqual(result['valid_ratio'], 0.75)
        self.assertEqual(result['mean_intensity'], 2.0)
        self.assertEqual(result['median_depth_raw'], 20)
        self.assertEqual(result['status'], 'VALID')

    def test_even_median_preserves_half_unit(self):
        scene = SimpleNamespace(rows=1, cols=2, depth_image=[10, 21], intensity_image=[2, 4])
        self.assertEqual(compute_stats(scene, (0, 1))['median_depth_raw'], 15.5)

    def test_mean_distance_uses_all_valid_ranges_and_converts_mm_to_m(self):
        scene = SimpleNamespace(rows=1, cols=5, depth_image=[1000, 2000, 9000, 0, 262144],
                                intensity_image=[10, 20, 30, 60000, 60000])
        result = compute_stats(scene, (0, 1, 2, 3, 4))
        self.assertEqual(result.get('mean_distance_m'), 4.0)
        self.assertEqual(result['median_depth_raw'], 2000)
        self.assertEqual(result['mean_intensity'], 20.0)
        self.assertEqual(result['valid_pixels'], 3)

    def test_insufficient_coverage_has_no_mean_distance(self):
        scene = SimpleNamespace(rows=1, cols=2, depth_image=[1000, 0], intensity_image=[10, 20])
        result = compute_stats(scene, (0, 1), min_valid_ratio=0.75)
        self.assertIn('mean_distance_m', result)
        self.assertIsNone(result['mean_distance_m'])

    def test_insufficient_coverage_is_not_valid(self):
        scene = SimpleNamespace(rows=1, cols=2, depth_image=[10, 0], intensity_image=[2, 4])
        result = compute_stats(scene, (0, 1), min_valid_ratio=0.75)
        self.assertEqual(result['status'], 'INSUFFICIENT_DATA')
        self.assertIsNone(result['mean_intensity'])
        self.assertEqual(result['valid_pixels'], 1)
        empty = compute_stats(scene, ())
        self.assertEqual(empty['status'], 'INSUFFICIENT_DATA')
        self.assertEqual(empty['valid_ratio'], 0.0)

    def test_mismatched_arrays_and_bad_indices_are_rejected(self):
        scene = SimpleNamespace(rows=1, cols=2, depth_image=[10], intensity_image=[2, 4])
        with self.assertRaises(ValueError):
            compute_stats(scene, (0, 1))
        scene.depth_image = [10, 20]
        with self.assertRaises(ValueError):
            compute_stats(scene, (-1,))
        with self.assertRaises(ValueError):
            compute_stats(scene, (2,))


if __name__ == '__main__':
    unittest.main()
