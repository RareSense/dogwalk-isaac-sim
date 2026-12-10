"""Unit tests for gate_encounter. Run from dogwalk-robotics: python -m unittest simulation/test_gate_encounter.py"""
from concurrent.futures import Future
import json
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.gate_encounter import CHECKPOINT, SAVE_SLOT, Encounter  # noqa: E402


class FakeGame:
    """The two things an Encounter asks of the game: its save folder and the reset call."""

    def __init__(self, folder: Path):
        self.save_dir = folder / "saves"
        self.resets = 0

    def reset_encounter(self):
        self.resets += 1
        done = Future()
        done.set_result({})
        return done


def frame(tick, phase="GAMEPLAY", epoch=1, beat="", opened=False):
    return {"tick": tick, "epoch": epoch, "world": {"phase": phase, "gate_beat": beat, "gate": [True, False, opened]}}


NO_CONTACT = {"pinda": 0, "chocomel": 0}


class EncounterTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.game = FakeGame(self.folder)
        self.lines = []
        self.encounter = Encounter(self.game, self.folder, limit_s=60.0, tags={"driver": "test"}, log=self.lines.append)

    def results(self):
        return [json.loads(line) for line in (self.folder / "encounter.jsonl").read_text().splitlines()]

    def test_the_checkpoint_is_where_continue_loads_it(self):
        self.assertEqual((self.game.save_dir / SAVE_SLOT).read_bytes(), CHECKPOINT.read_bytes())

    def test_an_attempt_starts_when_play_resumes_and_ends_when_the_walk_goes_on(self):
        e = self.encounter
        self.assertIsNone(e.step(frame(0, "MAIN_MENU"), 3, None, False, NO_CONTACT))
        self.assertIsNone(e.step(frame(3, "LOADING"), 3, None, False, NO_CONTACT))
        self.assertEqual(e.step(frame(600, "GAMEPLAY"), 3, None, False, NO_CONTACT), "started")
        self.assertIsNone(e.step(frame(1800, beat="INSPECT_GATE"), 3, {"angle_deg": 0.0}, False, NO_CONTACT))
        self.assertEqual(e.current.pinda_at_gate_s, 20.0)
        for tick in range(3000, 3300, 3):              # held for five seconds, one hold
            e.step(frame(tick, beat="OPEN_GATE"), 3, {"angle_deg": -3.7}, True, NO_CONTACT)
        e.step(frame(3303, beat="OPEN_GATE"), 3, {"angle_deg": -60.0}, False, {"pinda": 1, "chocomel": 0})
        self.assertEqual(e.step(frame(4200, opened=True), 3, {"angle_deg": -93.8}, False, NO_CONTACT), "ended")
        [record] = self.results()
        self.assertEqual(record["outcome"], "through")
        self.assertEqual((record["seconds"], record["held_s"], record["holds"]), (60.0, 5.0, 1))
        self.assertEqual((record["widest_deg"], record["contacts"]), (93.8, {"chocomel": 0, "pinda": 1}))
        self.assertEqual((record["number"], record["driver"]), (1, "test"))
        self.assertNotIn("start_tick", record)
        self.assertIsNone(e.step(frame(4203, opened=True), 3, None, False, NO_CONTACT))   # over until a reset

    def test_an_attempt_that_never_lets_pinda_through_ends_at_the_time_limit(self):
        e = self.encounter
        e.step(frame(0), 3, None, False, NO_CONTACT)
        self.assertIsNone(e.step(frame(3597), 3, None, True, NO_CONTACT))
        self.assertEqual(e.step(frame(3600), 3, None, True, NO_CONTACT), "ended")
        self.assertEqual(self.results()[0]["outcome"], "time limit")

    def test_a_reset_ends_the_attempt_and_waits_for_the_reloaded_level(self):
        e = self.encounter
        e.step(frame(0), 3, None, False, NO_CONTACT)
        e.reset()
        self.assertEqual(self.game.resets, 1)
        self.assertEqual(self.results()[0]["outcome"], "reset")
        # The old level can still send a frame or two in GAMEPLAY: no attempt starts from those.
        self.assertIsNone(e.step(frame(9, epoch=1), 3, None, False, NO_CONTACT))
        self.assertEqual(e.step(frame(12, "MAIN_MENU", epoch=2), 3, None, False, NO_CONTACT), "reloaded")
        self.assertIsNone(e.step(frame(15, "MAIN_MENU", epoch=2), 3, None, False, NO_CONTACT))
        self.assertEqual(e.step(frame(600, epoch=2), 3, None, False, NO_CONTACT), "started")
        self.assertEqual(e.current.number, 2)

    def test_the_checkpoint_goes_back_before_each_reset(self):
        (self.game.save_dir / SAVE_SLOT).write_text("saved over while playing")
        self.encounter.reset()
        self.assertEqual((self.game.save_dir / SAVE_SLOT).read_bytes(), CHECKPOINT.read_bytes())

    def test_it_is_done_after_the_attempts_asked_for(self):
        e = Encounter(self.game, self.folder, limit_s=1.0, attempts=1, log=self.lines.append)
        e.step(frame(0), 3, None, False, NO_CONTACT)
        self.assertFalse(e.done)
        self.assertEqual(e.step(frame(60), 3, None, False, NO_CONTACT), "ended")
        self.assertTrue(e.done)

    def test_the_status_line_follows_the_attempt(self):
        e = self.encounter
        self.assertEqual(e.status(), "starting")
        e.step(frame(0), 3, None, False, NO_CONTACT)
        self.assertIn("on their way", e.status())
        e.step(frame(3, beat="INSPECT_GATE"), 3, None, False, NO_CONTACT)
        self.assertIn("Pinda is at the gate", e.status())
        e.step(frame(6, beat="OPEN_GATE"), 3, None, True, NO_CONTACT)
        self.assertIn("Pinda waits", e.status())
        e.step(frame(9, opened=True), 3, None, False, NO_CONTACT)
        self.assertIn("the walk goes on", e.status())
        e.reset()
        self.assertEqual(e.status(), "back to the gate")


if __name__ == "__main__":
    unittest.main()
