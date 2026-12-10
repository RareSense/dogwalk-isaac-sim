"""Unit tests for image_metrics. Run: python -m unittest simulation/measure/test_image_metrics.py"""
import sys
from pathlib import Path
import unittest

import numpy as np

# The measured modules sit next to this file; import them from any working folder.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from image_metrics import VISIBLE_ERROR, difference


class DifferenceTest(unittest.TestCase):
    def test_identical_images_have_no_error(self):
        a = np.random.default_rng(1).uniform(0, 255, (8, 8, 3)).astype(np.float32)
        self.assertEqual(difference(a, a), {"mean_abs": 0.0, "p95": 0.0, "visible_share": 0.0})

    def test_uniform_offset(self):
        a = np.zeros((10, 10, 3), np.float32)
        self.assertEqual(difference(a, a + 4)["mean_abs"], 4.0)

    def test_visible_share_counts_only_large_errors(self):
        a = np.zeros((10, 10, 3), np.float32)
        b = a.copy()
        b[:2] = VISIBLE_ERROR + 1  # 20 of 100 pixels clearly different
        self.assertAlmostEqual(difference(a, b)["visible_share"], 0.2)

    def test_size_mismatch_is_an_error(self):
        with self.assertRaises(ValueError):
            difference(np.zeros((2, 2, 3)), np.zeros((3, 2, 3)))


if __name__ == "__main__":
    unittest.main()
