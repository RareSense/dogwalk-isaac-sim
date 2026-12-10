"""Write acceptance results into the DOGWALK checklist workbook, keeping its formulas and styles.

    python workbook.py limits [--workbook <xlsx>]           # copy limits.json into "Match limits"
    python workbook.py check <ID> <Result> --build <id> --evidence <text> [--workbook <xlsx>]
    python workbook.py pass-when <ID> <text> --reason <why> # correct a factually wrong pass condition
    python workbook.py summary [--workbook <xlsx>]          # pass counts by area

The "Counted" column and the sign-off totals are formulas in the workbook: a check counts once it
has a Pass, evidence, and the sign-off sheet's candidate as its tested build. openpyxl keeps those formulas but not their cached
values, so `summary` recomputes the counts the same way instead of reading cached cells.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import copy
from pathlib import Path
import sys

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent))
from limits import load  # noqa: E402

WORKBOOK = Path(__file__).resolve().parents[2] / "DOGWALK-native-gameplay-checklist.xlsx"
RESULTS = ("Unrun", "Pass", "Partial", "Fail", "Blocked")
FIRST_ROW = 5  # rows 1-4 are the title, note, sign-off link and header in every sheet
# Checks sheet columns
CHECK_ID, AREA, PASS_WHEN, EXISTING, RESULT, BUILD, EVIDENCE = 1, 3, 5, 6, 8, 9, 10
# Match limits sheet columns
LIMIT_ID, AGREED, PROOF, HOLDOUT = 1, 7, 8, 9


def rows_by_id(sheet, column: int = 1) -> dict[str, int]:
    return {str(sheet.cell(r, column).value): r for r in range(FIRST_ROW, sheet.max_row + 1)
            if sheet.cell(r, column).value}


def describe(entry: dict) -> str:
    numbers = "; ".join(f"{k} = {v}" for k, v in entry["numbers"].items() if not isinstance(v, dict))
    return entry["limit"] + (f" [{numbers}]" if numbers else "")


def write_limits(book) -> list[str]:
    """Copy every limit into the "Match limits" sheet, adding a held-back column if needed."""
    doc = load(require_complete=True)
    sheet = book["Match limits"]
    header = sheet.cell(4, HOLDOUT)
    if header.value != "Held-back check":
        template = sheet.cell(4, PROOF)
        header.value = "Held-back check"
        header._style = copy(template._style)
        sheet.column_dimensions[openpyxl.utils.get_column_letter(HOLDOUT)].width = \
            sheet.column_dimensions[openpyxl.utils.get_column_letter(PROOF)].width or 40
    rows = rows_by_id(sheet, LIMIT_ID)
    written = []
    for entry in doc["limits"]:
        row = rows.get(entry["id"])
        if row is None:
            raise KeyError(f"{entry['id']} has no row in the Match limits sheet")
        sheet.cell(row, AGREED).value = describe(entry)
        sheet.cell(row, PROOF).value = f"{doc['frozen']} · {entry['reference']}"
        cell = sheet.cell(row, HOLDOUT)
        cell.value = entry["holdout"]
        cell._style = copy(sheet.cell(row, PROOF)._style)
        written.append(entry["id"])
    return written


def set_check(book, check_id: str, result: str, build: str, evidence: str) -> None:
    if result not in RESULTS:
        raise ValueError(f"Result must be one of {RESULTS}")
    sheet = book["Checks"]
    row = rows_by_id(sheet).get(check_id)
    if row is None:
        raise KeyError(f"No check {check_id}")
    sheet.cell(row, RESULT).value = result
    sheet.cell(row, BUILD).value = build
    sheet.cell(row, EVIDENCE).value = evidence


def set_pass_condition(book, check_id: str, text: str, reason: str) -> str:
    """Replace a check's pass condition when it rests on a wrong fact. The old wording and the
    reason are kept in the check's evidence column so the change stays visible to reviewers.
    Returns the old wording."""
    sheet = book["Checks"]
    row = rows_by_id(sheet).get(check_id)
    if row is None:
        raise KeyError(f"No check {check_id}")
    old = sheet.cell(row, PASS_WHEN).value
    sheet.cell(row, PASS_WHEN).value = text
    note = f"Pass condition corrected: {reason} Previously: \"{old}\""
    evidence = sheet.cell(row, EVIDENCE).value
    sheet.cell(row, EVIDENCE).value = f"{evidence}\n{note}" if evidence else note
    return old


def summary(book) -> dict:
    """Recompute the workbook's own counting rule: Pass, evidence, and the tested build is the sign-off sheet's
    candidate (Sign-off!B5, as the Counted formula's EXACT test). Passes recorded on another build are listed
    apart: they are evidence, not counted."""
    sheet = book["Checks"]
    candidate = str(book["Sign-off"]["B5"].value or "").strip()
    areas, counted, results = Counter(), Counter(), Counter()
    elsewhere = []
    for row in range(FIRST_ROW, sheet.max_row + 1):
        check_id = sheet.cell(row, CHECK_ID).value
        if not check_id:
            continue
        area, result = sheet.cell(row, AREA).value, sheet.cell(row, RESULT).value
        build = str(sheet.cell(row, BUILD).value or "").strip()
        areas[area] += 1
        results[result] += 1
        if result == "Pass" and build and sheet.cell(row, EVIDENCE).value:
            if build == candidate:
                counted[area] += 1
            else:
                elsewhere.append(f"{check_id} on {build[:12]}")
    return {"candidate": candidate[:12], "checks": sum(areas.values()), "counted": sum(counted.values()),
            "passes_on_other_builds": elsewhere, "results": dict(results),
            "by_area": {area: f"{counted[area]}/{n}" for area, n in areas.items()}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workbook", type=Path, default=WORKBOOK)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("limits")
    check = commands.add_parser("check")
    check.add_argument("id")
    check.add_argument("result", choices=RESULTS)
    check.add_argument("--build", required=True)
    check.add_argument("--evidence", required=True)
    condition = commands.add_parser("pass-when")
    condition.add_argument("id")
    condition.add_argument("text")
    condition.add_argument("--reason", required=True)
    commands.add_parser("summary")
    args = parser.parse_args()

    book = openpyxl.load_workbook(args.workbook)
    if args.command == "summary":
        print(summary(book))
        return 0
    if args.command == "limits":
        print("Wrote limits:", ", ".join(write_limits(book)))
    elif args.command == "pass-when":
        old = set_pass_condition(book, args.id, args.text, args.reason)
        print(f"{args.id} pass condition replaced (was: {old})")
    else:
        set_check(book, args.id, args.result, args.build, args.evidence)
        print(f"{args.id} -> {args.result}")
    book.save(args.workbook)
    return 0


if __name__ == "__main__":
    sys.exit(main())
