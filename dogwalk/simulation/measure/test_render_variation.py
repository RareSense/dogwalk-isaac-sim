"""Unit tests for render_variation.compare. Run: python -m unittest simulation/measure/test_render_variation.py"""
import sys
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

# The measured modules sit next to this file; import them from any working folder.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_variation import compare


def write_frames(folder: Path, rows: list[dict], shades: dict[str, int]) -> None:
    (folder / "frames").mkdir(parents=True)
    with (folder / "frames.jsonl").open("w") as log:
        for row in rows:
            files = {}
            for variant, shade in shades.items():
                name = f"{row['tick']:06d}-{variant}.png"
                Image.fromarray(np.full((4, 4, 3), shade, np.uint8)).save(folder / "frames" / name)
                files[variant] = name
            log.write(json.dumps({**row, "files": files}) + "\n")


class CompareTest(unittest.TestCase):
    def test_envelope_is_largest_single_option_and_menus_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rows = [{"tick": 3000, "phase": "GAMEPLAY"}, {"tick": 30081, "phase": "MAIN_MENU"}]
            write_frames(out, rows, {"default": 100, "low": 102, "dof-off": 110, "aa-off": 101, "default-repeat": 100})
            result = compare(out)
        self.assertEqual(result["world_views"], 1)  # the menu view is not a 3D world view
        view = result["views"][0]
        self.assertEqual(view["options"]["low"]["mean_abs"], 2.0)
        self.assertEqual(view["envelope"]["mean_abs"], 10.0)  # depth of field is the largest change
        self.assertEqual(view["floor"]["mean_abs"], 0.0)
        self.assertEqual(result["envelope"]["mean_abs"]["max"], 10.0)

    def test_views_that_change_while_paused_are_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_frames(out, [{"tick": 573, "phase": "INTRO"}], {"default": 100, "low": 106, "default-repeat": 105})
            write_frames(out / "second", [{"tick": 3000, "phase": "GAMEPLAY"}], {"default": 100, "low": 104, "default-repeat": 100})
            # Merge the second view into the first run's log and frames.
            for png in (out / "second" / "frames").iterdir():
                png.rename(out / "frames" / png.name)
            with (out / "frames.jsonl").open("a") as log:
                log.write((out / "second" / "frames.jsonl").read_text())
            result = compare(out)
        self.assertEqual(result["world_views"], 1)
        self.assertEqual([e["tick"] for e in result["excluded"]], [573])

    def test_views_without_a_repeat_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_frames(out, [{"tick": 3000, "phase": "GAMEPLAY"}], {"default": 100, "low": 102})
            with self.assertRaises(ValueError):
                compare(out)


if __name__ == "__main__":
    unittest.main()
