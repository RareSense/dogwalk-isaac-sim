"""Assemble evidence from a clean RTX install and check every path in the fidelity register."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

from .independent_release import report


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def assemble(work, output, install="final-playable-release", portable_original=False):
    jobs = work / "jobs"
    package = json.loads((jobs / install / "package.json").read_text())
    root = Path(package["root"])
    stage = output / "verification"
    stage.mkdir(parents=True, exist_ok=False)
    installed = {
        "isaac-story": "fresh-final-isaac",
        "mujoco": "fresh-final-mujoco",
        "legged": "fresh-final-lab",
        "seat": "fresh-final-keyboard",
        "animals": "fresh-final-animals",
        "controls": "fresh-final-input",
    }
    if install=="final-hinged-world":
        installed = {"isaac-story":"hinged-installed-isaac","mujoco":"hinged-installed-mujoco",
                     "legged":"hinged-installed-lab","seat":"hinged-installed-seat",
                     "animals":"hinged-installed-animals","controls":"hinged-installed-controls"}

    def copy(src, name):
        dst = stage / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    for group, job in installed.items():
        folder = jobs / job
        if int((folder / "exit.txt").read_text().strip()):
            raise ValueError(f"Unsuccessful install check in {job}")
        for path in sorted(folder.rglob("*.json")):
            if path.name.endswith(".warnings.json"):
                continue
            rel = path.relative_to(folder)
            if group == "seat":
                rel = path.relative_to(folder / "drive")
            copy(path, Path("installed") / group / rel)
    copy(stage / "installed/controls/compare-inputs/result.json", "same-input/result.json")
    for folder, name in (("story-original-a/story", "studio-route"), ("original-alternate-entry/play", "alternate-route")):
        for file in ("walking.json", "native-result.json"):
            copy(jobs / folder / file, Path("original") / name / file)
    for name in ("studio-route", "alternate-route"):
        played = json.loads((stage / "original" / name / "walking.json").read_text())
        native = json.loads((stage / "original" / name / "native-result.json").read_text())
        if not (played["success"] and played["checkpoints"] == 0 and played["next_new_game_started"]
                and played["returned_to_title"] and played["credit_slides_seen"] == played["credit_slides_in_release"] == 25
                and native["exit"] == 0):
            raise ValueError(f"Unfinished source-game playthrough in {name}")
    if portable_original:
        run=jobs/"installed-original-from-download"
        if (run/"exit.txt").read_text().strip()!="0":
            raise ValueError("Original playthrough from the downloaded world failed")
        for name in ("native-result.json","walking.json"):
            copy(run/"story"/name,Path("original/from-download")/name)
        copy(run/"portable.json","original/from-download/portable.json")
        source=json.loads((stage/"original/from-download/walking.json").read_text())
        native=json.loads((stage/"original/from-download/native-result.json").read_text())
        portable=json.loads((stage/"original/from-download/portable.json").read_text())
        if not (portable["world_sha256"]==package["sha256"] and source["success"] and source["checkpoints"]==0 and
                source["credit_slides_seen"]==source["credit_slides_in_release"]==25 and source["returned_to_title"]
                and source["next_new_game_started"] and native["exit"]==0):
            raise ValueError("The portable original failed its end-to-end checks")
        photos=jobs/"installed-studio-photos"
        if (photos/"photography.json").is_file():
            receipt=json.loads((photos/"photography.json").read_text())
            if receipt["world_sha256"]!=package["sha256"]:raise ValueError("Photographs are from a different world")
            copy(photos/"photography.json","photos/measurements.json")
            for name in ("game-and-simulation.jpg","source-frames.json"):
                copy(photos/"captures/comparison"/name,Path("photos")/name)
        g1=jobs/"g1-clearing-transfer"
        if (g1/"experiment.json").is_file():
            extra=json.loads((g1/"experiment.json").read_text())
            if extra["world_sha256"]!=package["sha256"]:raise ValueError("G1 experiment used a different world")
            for sample in sorted(g1.rglob("*.json")):
                if not sample.name.endswith(".warnings.json"):
                    copy(sample,Path("g1-clearing")/sample.relative_to(g1))
    for file in (work / "evidence").glob("cleanup-*.json"):
        copy(file, Path("storage") / file.name)
    copy(work / "evidence/independent-audit/reference-criteria.json", "fidelity/reference-criteria.json")
    copy(work / "src/simulation/acceptance/limits.json", "fidelity/limits.json")
    copy(work / "evidence/independent-audit/renderer-shader.json", "installed/animals/renderer-shader.json")
    if install=="final-hinged-world":
        extra=jobs/"unseen-mouse-control"
        if (extra/"exit.txt").read_text().strip()!="0":
            raise ValueError("The new mouse-control comparison did not finish")
        copy(extra/"mouse/input.jsonl.gz","unseen-mouse/original-inputs.jsonl.gz")
        for name in ("result.json","same-input.jsonl.gz"):
            copy(work/"evidence/bank-mouse-curve"/name,Path("unseen-mouse")/name)
        for name in ("display.json","episode-metadata.json"):
            copy(jobs/"hinged-windows-launcher/drive"/name,Path("installed/windows-launcher")/name)
    with (work / "artifacts" / package["name"]).open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != package["sha256"]:
            raise ValueError("Installed release hash does not match the downloadable ZIP")
    coverage = report(stage / "fidelity/reference-criteria.json", package["sha256"], stage / "same-input/result.json",
                      stage / "installed/animals/probes.json", stage / "installed/seat/display.json", stage / "fidelity",root)
    verified = {
        "package": {k: package[k] for k in ("name", "sha256", "bytes", "entries")},
        "renderer_and_physics_machine": "RTX laptop",
        "installed_runs": installed,
        "fidelity": coverage,
        "evidence_paths": "Paths beginning with release/ refer to the extracted DOGWALK world ZIP. Other paths are in this verification archive.",
        "operator": "The local desktop driving measurements use automated keyboard input. The human recording is deferred.",
        "learning": "See evidence/previous in the world ZIP for the datasets, policies, protocol and transfer results.",
        "real_robot": "No physical-robot trial was run.",
    }
    if install=="final-hinged-world":
        verified["test_roles"]="The studio route, the alternate item route and the first mouse opening were used in development. The separate mouse-curve trial was collected after changing the actor rules. Neither the synthetic inputs nor the alternate pilot constitute a second human tester."
    if portable_original:
        verified["original_from_clean_install"]="original/from-download/portable.json"
    (stage / "verification.json").write_text(json.dumps(verified, indent=2))
    with (stage / "fidelity/64-checks.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            link = Path(row["evidence"])
            target = root.joinpath(*link.parts[1:]) if link.parts[0] == "release" else stage / link
            if not target.is_file():
                raise FileNotFoundError(f"{row['id']} links to {row['evidence']}")
    manifest = {p.relative_to(stage).as_posix(): sha(p) for p in sorted(stage.rglob("*")) if p.is_file()}
    (stage / "SHA256.json").write_text(json.dumps(manifest, indent=2))
    temp = output / "receipts.zip"
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for file in sorted(stage.rglob("*")):
            if file.is_file():
                z.write(file, file.relative_to(stage).as_posix())
    with zipfile.ZipFile(temp) as z:
        if z.testzip():
            raise ValueError("Damaged verification archive")
    digest = sha(temp)
    bundle = work / "artifacts" / f"DOGWALK-verified-{digest[:12]}.zip"
    temp.replace(bundle)
    summary = dict(name=bundle.name, sha256=digest, bytes=bundle.stat().st_size, fidelity=coverage["status_counts"])
    (output / "package.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary), flush=True)
    return bundle
