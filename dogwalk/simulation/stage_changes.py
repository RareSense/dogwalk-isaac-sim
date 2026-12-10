"""Profiling aid: count the USD changes each presented frame makes, and log where structure changed.

Structural changes (resyncs: prims created, activated, de-instanced, relationships retargeted) make the
renderer rebuild part of its scene, which is a common cause of long render stalls. Used only with
run_native_gameplay.py --profile: the counts become the `usd_resyncs` and `usd_changes` columns of
profile.csv, and resyncs.log lists the first resynced paths per tick.

changes.json tallies the changed properties over the run by property name and by stage branch (the first two
levels under the root, e.g. /World/Wildlife), to tell which updates cost the renderer: Kit's render call took
12.6 ms in frames with almost no changes and about 31 ms from 50 changes up (profile 12-08), so some kinds of
change carry a fixed cost.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from pxr import Tf, Usd

PATHS_PER_LINE = 6


class StageChanges:
    def __init__(self, stage, profile, log_path: Path):
        self.profile = profile
        self.tick = 0
        self.log = log_path.open("w", encoding="utf-8")
        self.summary_path = log_path.with_name("changes.json")
        self.by_property: Counter = Counter()
        self.by_branch: Counter = Counter()
        self.listener = Tf.Notice.Register(Usd.Notice.ObjectsChanged, self._changed, stage)

    def _changed(self, notice, sender):
        resynced = notice.GetResyncedPaths()
        if resynced:
            self.profile.count("usd_resyncs", len(resynced))
            self.log.write(f"{self.tick} {len(resynced)} " + " ".join(map(str, resynced[:PATHS_PER_LINE])) + "\n")
        changed = notice.GetChangedInfoOnlyPaths()
        self.profile.count("usd_changes", len(changed))
        for path in changed:
            self.by_property[path.name if path.IsPropertyPath() else "(prim)"] += 1
            self.by_branch[branch(path)] += 1

    def close(self):
        self.listener.Revoke()
        self.log.close()
        self.summary_path.write_text(json.dumps({"by_property": self.by_property.most_common(40),
                                                 "by_branch": self.by_branch.most_common(40)}, indent=1) + "\n")


def branch(path) -> str:
    """The first two levels of a changed path's prim, e.g. /World/Wildlife."""
    parts = str(path.GetPrimPath()).split("/")[1:3]
    return "/" + "/".join(parts)
