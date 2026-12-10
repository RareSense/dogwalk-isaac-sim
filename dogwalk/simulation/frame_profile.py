"""Optional per-frame stage timings for the native player loop (run_native_gameplay.py --profile).

Each presented frame becomes one CSV row: the time since the previous presented frame and the time
spent in each named stage since then (milliseconds). Stage time from loop iterations that did not
present a frame is carried into the next presented frame, so the stages always add up to (at most)
the frame interval. Counters (`count`) add plain per-frame totals, such as how many scene changes a
frame made, so stalls can be matched to their cause; their columns are named with the COUNTER_PREFIX.
When profiling is off, `FrameProfile.disabled()` makes every call a no-op.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import csv
from pathlib import Path
import time


COUNTER_PREFIX = "n_"


class FrameProfile:
    def __init__(self, path: Path | None):
        self.enabled = path is not None
        self.stages: dict[str, float] = {}
        self.names: list[str] = []
        self.counters: dict[str, float] = {}
        self.counter_names: list[str] = []
        self.rows: list[dict] = []
        self.path = path
        self.last = time.perf_counter()

    @classmethod
    def disabled(cls) -> "FrameProfile":
        return cls(None)

    def stage(self, name: str):
        """Context manager that adds the enclosed time to `name` for the current frame."""
        return self._timed(name) if self.enabled else nullcontext()

    @contextmanager
    def _timed(self, name: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            if name not in self.stages:
                self.stages[name] = 0.0
                if name not in self.names:
                    self.names.append(name)
            self.stages[name] += time.perf_counter() - start

    def count(self, name: str, amount: float = 1) -> None:
        """Add `amount` to the per-frame counter `name` (column COUNTER_PREFIX + name, after the stage times)."""
        if not self.enabled:
            return
        name = COUNTER_PREFIX + name
        if name not in self.counters:
            self.counters[name] = 0
            if name not in self.counter_names:
                self.counter_names.append(name)
        self.counters[name] += amount

    def presented(self, tick: int) -> None:
        """Close the current frame: record its interval, stage times and counters, then start the next."""
        if not self.enabled:
            return
        now = time.perf_counter()
        row = {"tick": tick, "frame_ms": round((now - self.last) * 1000, 3)}
        row.update({name: round(self.stages.get(name, 0.0) * 1000, 3) for name in self.names})
        row.update({name: self.counters.get(name, 0) for name in self.counter_names})
        self.rows.append(row)
        self.stages.clear()
        self.counters.clear()
        self.last = now

    def close(self) -> None:
        if not self.enabled or not self.rows:
            return
        with open(self.path, "w", newline="", encoding="ascii") as f:
            writer = csv.DictWriter(f, fieldnames=["tick", "frame_ms", *self.names, *self.counter_names],
                                    restval=0.0)
            writer.writeheader()
            writer.writerows(self.rows)
