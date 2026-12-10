"""Load and validate the frozen acceptance limits (limits.json).

limits.json is the single source of truth for how close the native DOGWALK scene must be to the
release. The checklist workbook's "Match limits" sheet is written from it (see workbook.py), so the
code and the spreadsheet cannot disagree.
"""
from __future__ import annotations

import json
from pathlib import Path

LIMITS_FILE = Path(__file__).with_name("limits.json")
REQUIRED = ("id", "measures", "checks", "limit", "numbers", "basis", "reference", "holdout")


class LimitsError(ValueError):
    """limits.json is malformed or not yet complete."""


def load(path: Path = LIMITS_FILE, require_complete: bool = False) -> dict:
    """Return the parsed limits document.

    With require_complete=True, any field still marked PENDING raises LimitsError: limits are only
    frozen once every reference and held-back check exists.
    """
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    seen = set()
    for entry in doc.get("limits", []):
        missing = [key for key in REQUIRED if key not in entry]
        if missing:
            raise LimitsError(f"{entry.get('id', '?')} is missing {missing}")
        if entry["id"] in seen:
            raise LimitsError(f"Duplicate limit id {entry['id']}")
        seen.add(entry["id"])
        if require_complete:
            pending = [key for key in REQUIRED if "PENDING" in json.dumps(entry[key])]
            if pending:
                raise LimitsError(f"{entry['id']} still has pending fields: {pending}")
    if not seen:
        raise LimitsError("No limits defined")
    return doc


def by_id(doc: dict) -> dict[str, dict]:
    return {entry["id"]: entry for entry in doc["limits"]}
