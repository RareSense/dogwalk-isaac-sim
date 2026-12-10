"""Unit tests for the probe pairing in check_gate_clearance. Run: python -m unittest simulation/test_check_gate_clearance.py"""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.check_gate_clearance import PROBE_LENGTH_M, reverse_partners, same_surface_from_inside  # noqa: E402

RELEASE_GRIDS = (Path(__file__).resolve().parents[1] / "build/native-gameplay-check/rtx/d7b0cf325257"
                 / "gate-revisits/original/early/gate-grids.json")


def probe(start, direction, shape="", distance=None):
    return {"from": start, "dir": direction, "shape": shape, "distance": distance}


class PairingTest(unittest.TestCase):
    def test_each_probe_finds_the_reverse_probe_on_its_segment(self):
        forward = probe([0.0, 0.2, 0.0], [1.0, 0.0, 0.0])
        backward = probe([PROBE_LENGTH_M, 0.2, 0.0], [-1.0, 0.0, 0.0], "COL-collision_primitive-OPEN", 0.8)
        self.assertEqual(reverse_partners([forward, backward]), {0: 1, 1: 0})

    def test_exit_face_matching_the_reverse_entry_counts_as_the_same_surface(self):
        miss = probe([0.0, 0.2, 0.0], [1.0, 0.0, 0.0])
        entry = probe([PROBE_LENGTH_M, 0.2, 0.0], [-1.0, 0.0, 0.0], "COL-collision_primitive-OPEN", 0.8)
        self.assertTrue(same_surface_from_inside(miss, entry, PROBE_LENGTH_M - 0.8 + 0.001, "OPEN"))
        self.assertFalse(same_surface_from_inside(miss, entry, PROBE_LENGTH_M - 0.8 + 0.01, "OPEN"))  # a different surface
        self.assertFalse(same_surface_from_inside(miss, entry, 0.6, "CLOSED"))  # a different shape
        self.assertFalse(same_surface_from_inside(miss, None, 0.6, "OPEN"))  # no reverse probe to compare

    @unittest.skipUnless(RELEASE_GRIDS.is_file(), "release gate grids not present")
    def test_the_five_open_gate_edge_probes_in_the_release_data(self):
        rows = json.loads(RELEASE_GRIDS.read_text())["open"]
        partners = reverse_partners(rows)
        self.assertEqual(len(partners), len(rows))  # every probe has its reverse
        for index in (0, 13, 26, 39, 52):  # release: no hit; native PhysX: OPEN at 0.60404 m
            partner = rows[partners[index]]
            self.assertTrue(same_surface_from_inside(rows[index], partner, 0.6040350794792175, "OPEN"))


if __name__ == "__main__":
    unittest.main()
