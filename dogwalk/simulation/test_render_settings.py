"""Tests for render_settings (no Kit needed).
Run from dogwalk-robotics: python -m unittest simulation/test_render_settings.py"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.render_settings import COST_SETTINGS, current  # noqa: E402


class CurrentTest(unittest.TestCase):
    def test_reads_every_setting_once(self):
        values = {key: index for index, key in enumerate(COST_SETTINGS)}
        self.assertEqual(len(set(COST_SETTINGS)), len(COST_SETTINGS))
        self.assertEqual(current(values), values)

    def test_unset_settings_read_as_none(self):
        self.assertEqual(set(current({}).values()), {None})


if __name__ == "__main__":
    unittest.main()
