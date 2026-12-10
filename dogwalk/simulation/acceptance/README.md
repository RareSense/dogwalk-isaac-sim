# Acceptance limits

`limits.json` is the single source of truth for how closely the native DOGWALK scene must match the
release: rows M1–M8 of the checklist's "Match limits" sheet. Each entry gives:

- the checks it governs;
- the limit in words and in numbers;
- the basis (why that number);
- the reference evidence;
- the **held-back check**: a route or view that is never used while tuning a fix. A fix only counts once it also passes there.

Rules:

1. Limits are fixed before a candidate is judged and are never loosened to let a candidate pass.
2. The release is the reference. Allowances come from the release's own spread, its own tolerances
   or its shipped settings.
3. The native player runs the release's own game code, so whatever that code decides must match
   exactly. The wider "translated" limits apply once a behaviour is rebuilt in the simulator.

Tools:

- `limits.py` loads and validates the file. `load(require_complete=True)` refuses anything still marked `PENDING`.
- `workbook.py` keeps the checklist workbook in step:
  - `python workbook.py limits` writes the limits and held-back checks into "Match limits".
  - `python workbook.py check <ID> <Result> --build <id> --evidence <text>` records a check result.
  - `python workbook.py summary` recounts the passes with the workbook's own rule: a Pass with a build ID and evidence.

The reference measurements behind the numbers are in `simulation/measure/`.
