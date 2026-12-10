# Gameplay acceptance criteria

The checklist evaluates how closely a particular Isaac player build reproduces DOGWALK v1.0.4. A check counts towards sign-off only when its result is `Pass`, its evidence cell is populated and its tested build ID matches the candidate in `Sign-off!B5`. The workbook records passes on other builds separately. [Published workbook](https://github.com/RareSense/dogwalk-isaac-sim/blob/main/docs/DOGWALK-native-gameplay-checklist.xlsx)

## Reference and thresholds

The eight entries M1–M8 in `limits.json` define the quantities, units, acceptance thresholds, reference measurements and held-out routes or views. Fix the thresholds before evaluating a candidate. Reserve the held-out inputs for evaluation. Game decisions still made by the original scripts must match the release exactly. The file specifies separate tolerances for behaviours implemented in a simulator. [Frozen limits](limits.json) · [Measurement procedure](../measure/README.md)

## Recalculate the published counts

Run the following from the root of the public GitHub checkout.

```sh
python -m pip install openpyxl
python dogwalk/simulation/acceptance/workbook.py --workbook docs/DOGWALK-native-gameplay-checklist.xlsx summary
```

The Log 02 snapshot contains **27 counted passes out of 64 checks** on `15fb0def7eb6`. There are three passes on another build, 28 partial results, four blocked and two failed. `summary` reads the stored results and recomputes the counts without modifying the workbook. Recording a single playthrough does not complete the individual checks.

## Record a new candidate

Point `--workbook` at a working copy of the workbook. As a global option it comes before the subcommand. The following examples use `candidate.xlsx` in the current directory.

```sh
python dogwalk/simulation/acceptance/workbook.py --workbook candidate.xlsx limits
python dogwalk/simulation/acceptance/workbook.py --workbook candidate.xlsx check REF-06 Pass --build BUILD_ID --evidence "Trace filename and timecode"
```

`limits` copies the frozen thresholds and held-out cases into the **Match limits** sheet. `check` writes the result, tested build ID and evidence as supplied. Replace the example ID and evidence with the actual observations. `limits.load(require_complete=True)` validates the threshold file and rejects entries containing `PENDING`. Evidence paths in the historical workbook refer to the development runs. Some recordings are available only in those run folders. [Workbook tool](workbook.py)
