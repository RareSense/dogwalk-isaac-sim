"""The gate scene of the log 02 video, to play and to score (run_native_gameplay --encounter).

The release's own save, made by the walking test on its story route a few metres before the gate (CHECKPOINT:
`run_native_gameplay.py --check story-route --save-gate-checkpoint 6`), is put where the title's Continue loads it.
The walking test presses Continue and walks Chocomel on along the story route (or you play him, --dog player), and
Pinda goes through the release's gate sequence. A robot in the leaf's swing stops the leaf (gate_mechanism.py), the
gate rule reads BLOCKED (gate_rule.py), and the release holds Pinda pushing (pond_replay.gd) until the way is clear.

An attempt begins when play resumes after Continue. It ends when the release has finished its gate sequence
(GameStatus.gate_opened: the walk goes on), when `limit_s` game seconds have passed, or at a reset. Each attempt is a
line of encounter.jsonl: how it ended and when, when Pinda reached the gate, how long and how often the release held
her because the robot was in the way, the widest the gate opened, and each time the robot touched Pinda or Chocomel.

A reset goes back to the checkpoint the way a player would (pond_replay.gd host_encounter_reset): the pause menu's
Main Menu, then Continue. The checkpoint is put back first, since the release saves over its slot while it plays.
On the reloaded level's first frame the host puts the robot back where it started and the gate leaf shut, at rest
(native_robot.RestPose), before the level latches the gate again.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

CHECKPOINT = Path(__file__).with_name("gate-checkpoint.save")
SAVE_SLOT = "savegame_0.save"      # the release's save file (save_manager.gd), the one Continue loads
TIME_LIMIT_S = 120.0
CHARACTERS = {"Dog": "chocomel", "Child": "pinda"}   # /World/CharacterContacts/<actor>


@dataclass
class Attempt:
    number: int
    start_tick: int
    seconds: float = 0.0
    pinda_at_gate_s: float | None = None    # the release started its gate sequence
    held_s: float = 0.0                     # the release held Pinda because the gate read BLOCKED
    holds: int = 0
    widest_deg: float = 0.0                 # how far the gate opened
    contacts: dict = field(default_factory=lambda: dict.fromkeys(CHARACTERS.values(), 0))
    outcome: str | None = None              # "through" (the walk went on), "time limit" or "reset"
    held: bool = False

    def record(self) -> dict:
        record = asdict(self)
        for key in ("start_tick", "held"):
            del record[key]
        for key in ("seconds", "held_s", "widest_deg"):
            record[key] = round(record[key], 2)
        return record


class Encounter:
    """Attempts and resets. The host calls `step()` with every game step and acts on what it returns, and calls
    `reset()` to go back to the checkpoint (R, or a controller's attempt that has ended)."""

    def __init__(self, game, output: Path, limit_s: float = TIME_LIMIT_S, attempts: int | None = None,
                 checkpoint: Path = CHECKPOINT, tags: dict | None = None, log=print):
        self.game, self.limit_s, self.attempts, self.checkpoint, self.log = game, limit_s, attempts, checkpoint, log
        self.tags = tags or {}
        self.results = output / "encounter.jsonl"
        self.finished: list[dict] = []
        self.current: Attempt | None = None
        self.epoch = None
        self.reloading = False
        self.place_checkpoint()

    @property
    def done(self) -> bool:
        """Every attempt asked for (--attempts) has ended."""
        return self.attempts is not None and len(self.finished) >= self.attempts

    def place_checkpoint(self) -> None:
        self.game.save_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.checkpoint, self.game.save_dir / SAVE_SLOT)

    def reset(self) -> None:
        """Back to the checkpoint. An attempt still running ends as "reset"."""
        if self.current is not None and self.current.outcome is None:
            self.end("reset")
        self.current = None
        self.place_checkpoint()
        self.game.reset_encounter().result()
        self.reloading = True

    def step(self, frame: dict, ticks: int, gate: dict | None, held: bool, contacts: dict) -> str | None:
        """Account one game step of `ticks` ticks. `gate`: robot_runtime.gate_report; `held`: the release holds Pinda;
        `contacts`: CharacterContacts.take(). Returns "reloaded" on the first frame of a level reloaded by a reset
        (put the robot and the gate leaf back now), "started" when an attempt begins, "ended" when it ends."""
        if frame["epoch"] != self.epoch:
            reloaded, self.epoch = self.epoch is not None, frame["epoch"]
            if reloaded and self.reloading:
                self.reloading = False
                return "reloaded"
        world = frame["world"]
        if self.current is None:
            if world["phase"] != "GAMEPLAY" or self.reloading or self.done:
                return None
            self.current = Attempt(len(self.finished) + 1, frame["tick"])
            return "started"
        attempt = self.current
        if attempt.outcome is not None:
            return None
        attempt.seconds = (frame["tick"] - attempt.start_tick) / 60.0
        if attempt.pinda_at_gate_s is None and world.get("gate_beat"):
            attempt.pinda_at_gate_s = round(attempt.seconds, 2)
        if held:
            attempt.held_s += ticks / 60.0
            if not attempt.held:
                attempt.holds += 1
        attempt.held = held
        if gate is not None:
            attempt.widest_deg = max(attempt.widest_deg, -gate["angle_deg"])
        for name, count in contacts.items():
            attempt.contacts[name] += count
        if world["gate"][2]:
            self.end("through")
        elif attempt.seconds >= self.limit_s:
            self.end("time limit")
        else:
            return None
        return "ended"

    def end(self, outcome: str) -> dict:
        self.current.outcome = outcome
        record = {**self.current.record(), **self.tags}
        self.finished.append(record)
        with self.results.open("a", encoding="utf-8") as results:
            results.write(json.dumps(record) + "\n")
        self.log("DOGWALK encounter attempt " + json.dumps(record))
        return record

    def status(self) -> str:
        """One line for the player's window title."""
        attempt = self.current
        if attempt is None:
            return "back to the gate" if self.reloading else "starting"
        if attempt.outcome == "through":
            return f"attempt {attempt.number}: the walk goes on (Pinda held {attempt.held_s:.1f} s); R to try again"
        if attempt.outcome is not None:
            return f"attempt {attempt.number}: {attempt.outcome}; R to try again"
        if attempt.held:
            return f"attempt {attempt.number}: the gate is blocked, Pinda waits ({attempt.held_s:.1f} s)"
        if attempt.pinda_at_gate_s is not None:
            return f"attempt {attempt.number}: Pinda is at the gate"
        return f"attempt {attempt.number}: Chocomel and Pinda are on their way"


class CharacterContacts:
    """Contact onsets between the robot and the characters: PhysX contact reports on the characters' kinematic
    contact bodies (/World/CharacterContacts/Dog and /Child, actor_contacts.py), which touch nothing static, so
    the reports stay few. Make it before physics starts."""

    def __init__(self, stage, robot_root: str):
        from omni.physx import get_physx_simulation_interface
        from pxr import PhysxSchema, Usd, UsdPhysics
        for actor in CHARACTERS:
            for prim in Usd.PrimRange(stage.GetPrimAtPath("/World/CharacterContacts/" + actor)):
                if prim.HasAPI(UsdPhysics.RigidBodyAPI):
                    PhysxSchema.PhysxContactReportAPI.Apply(prim).CreateThresholdAttr(0.0)
        self.robot = robot_root.rstrip("/") + "/"
        self.onsets = dict.fromkeys(CHARACTERS.values(), 0)
        self.subscription = get_physx_simulation_interface().subscribe_contact_report_events(self._report)

    def _report(self, headers, _data) -> None:
        from omni.physx.bindings._physx import ContactEventType
        from pxr import PhysicsSchemaTools
        for header in headers:
            if header.type != ContactEventType.CONTACT_FOUND:
                continue
            a, b = (str(PhysicsSchemaTools.intToSdfPath(path)) for path in (header.actor0, header.actor1))
            for robot, other in ((a, b), (b, a)):
                parts = other.split("/")
                if robot.startswith(self.robot) and other.startswith("/World/CharacterContacts/") and len(parts) > 3:
                    self.onsets[CHARACTERS[parts[3]]] += 1

    def take(self) -> dict:
        """The onsets since the last call."""
        taken, self.onsets = self.onsets, dict.fromkeys(CHARACTERS.values(), 0)
        return taken
