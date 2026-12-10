"""Unit tests for the game panel's input hand-off (checklist UI-03: capture and release across focus changes).

Kit's modules are replaced by stand-ins, so this runs anywhere: python -m unittest standalone/test_panel.py
"""
import sys
from pathlib import Path
import unittest
from unittest import mock

EXTENSION = Path(__file__).resolve().parent / "exts" / "nova.dogwalk" / "nova_dogwalk"


def load_panel():
    """Import panel.py with stand-ins for carb and omni (its only Kit dependencies)."""
    stand_ins = {name: mock.MagicMock() for name in ("carb", "carb.input", "carb.windowing", "omni", "omni.appwindow", "omni.ui")}
    stand_ins["carb"].input = stand_ins["carb.input"]
    stand_ins["carb"].windowing = stand_ins["carb.windowing"]
    stand_ins["omni"].ui = stand_ins["omni.ui"]
    stand_ins["omni"].appwindow = stand_ins["omni.appwindow"]
    with mock.patch.dict(sys.modules, stand_ins):
        sys.path.insert(0, str(EXTENSION))
        try:
            sys.modules.pop("panel", None)
            import panel
            return panel
        finally:
            sys.path.remove(str(EXTENSION))


class FocusTest(unittest.TestCase):
    def setUp(self):
        self.panel_module = load_panel()
        self.events = []
        self.panel = self.panel_module.GamePanel(self.events.append)
        self.panel.window.focused = True

    def test_losing_focus_releases_held_buttons_and_keys_and_the_pointer(self):
        panel = self.panel
        panel.pointer_armed, panel.cursor_owner, panel.old_cursor_mode = True, True, "NORMAL"
        panel.mouse_buttons = {0}
        panel.last_mouse = (.25, .75)
        panel.focus_changed(False)
        self.assertIn({"kind": "button", "button": 1, "pressed": False, "x": .25, "y": .75}, self.events)
        self.assertEqual(self.events[-1], {"kind": "release"})  # held keys are let go in the game
        self.assertFalse(panel.pointer_armed or panel.cursor_owner or panel.mouse_buttons)
        panel.windowing.set_cursor_mode.assert_called_with(panel.host, "NORMAL")  # the cursor comes back

    def test_the_pointer_is_not_taken_again_until_the_player_clicks_in_the_panel(self):
        panel = self.panel
        panel.wants_relative = True
        panel.windowing.get_cursor_position.return_value = (0, 0)
        panel.focus_changed(False)
        panel.window.focused = True
        panel.poll_mouse()
        self.assertFalse(panel.cursor_owner)
        panel.pointer_armed = True  # what a click in the panel does (button_down)
        panel.poll_mouse()
        self.assertTrue(panel.cursor_owner)

    def test_relative_moves_carry_screen_pixels(self):
        panel = self.panel
        panel.wants_relative, panel.pointer_armed = True, True
        panel.size = (1280, 720)
        panel.image.computed_width, panel.image.computed_height = 1000, 562.5
        self.panel_module.ui.Workspace.get_dpi_scale.return_value = 1.0
        panel.windowing.get_cursor_position.side_effect = [(500, 300), (500, 300), (532, 300)]
        for _ in range(3):
            panel.poll_mouse()
        move = next(e for e in self.events if e["kind"] == "relative")
        self.assertEqual((move["screen_dx"], move["screen_dy"]), (32, 0))
        self.assertAlmostEqual(move["dx"], 32 / 1000)


if __name__ == "__main__":
    unittest.main()
