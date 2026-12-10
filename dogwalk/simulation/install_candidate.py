"""Install a candidate build on the RTX from builds already there, and verify every member.

A candidate is the packager's manifest (`package_native_gameplay.py`, candidate.json: build_id and the SHA-256 of
every member). Instead of uploading the whole package, the installer takes each member from where an identical copy
already sits: the previous installed build for members that did not change, then any further folders laid out like
the package (the perf copy, an upload folder) for the rest. A file is only taken after its SHA-256 matches the
manifest, so the target holds exactly the candidate or the installer says what is missing.

    python install_candidate.py TARGET CANDIDATE_JSON PREVIOUS_BUILD [SOURCE ...]

- TARGET must be named after the build (first 12 characters of build_id) and must not be a source.
- Members are copied; DOGWALK.pck (1.4 GB, only ever read) is hard-linked, as the 12-04 cleanup did for every build.
- Members already in TARGET with the right hash are kept, so the installer can be rerun after uploading the
  missing ones into a source folder or straight into TARGET.
- Nothing in the source folders is changed. candidate.json and installation.json (a receipt) are written to TARGET
  only when every member is in place; the exit code is 1 while members are missing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path, PurePosixPath

LINKED = {"DOGWALK.pck"}


def checksum(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build_id(hashes: dict) -> str:
    """The packager's build ID: the SHA-256 of the member hashes as compact sorted JSON."""
    return hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def member_path(root: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or ":" in name or "\\" in name:
        raise ValueError(f"unsafe member name {name!r}")
    return root.joinpath(*relative.parts)


def install(target: Path, manifest: dict, previous: Path, sources: list[Path]) -> dict:
    hashes = manifest["sha256"]
    ident = build_id(hashes)
    if ident != manifest["build_id"]:
        raise ValueError("candidate.json: build_id does not match its member hashes")
    if target.name != ident[:12]:
        raise ValueError(f"target folder must be named {ident[:12]}")
    if any(target.resolve() == folder.resolve() for folder in [previous, *sources]):
        raise ValueError("target must not be one of the sources")
    previous_hashes = json.loads((previous / "candidate.json").read_text())["sha256"]
    origin, missing = {}, []
    for name, expected in sorted(hashes.items()):
        dest = member_path(target, name)
        if dest.is_file() and checksum(dest) == expected:
            origin[name] = "kept"
            continue
        found = None
        if previous_hashes.get(name) == expected and member_path(previous, name).is_file():
            found = member_path(previous, name)
        else:
            for folder in sources:
                candidate = member_path(folder, name)
                if candidate.is_file() and checksum(candidate) == expected:
                    found = candidate
                    break
        if found is None:
            missing.append(name)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest.unlink()
        if name in LINKED:
            os.link(found, dest)
        else:
            shutil.copyfile(found, dest)
        if checksum(dest) != expected:
            raise ValueError(f"{name}: copied file does not match the manifest")
        origin[name] = "previous" if found.is_relative_to(previous) else str(next(
            folder for folder in sources if found.is_relative_to(folder)))
    receipt = {"build": ident, "members": len(hashes), "missing": missing,
               "from_previous": sum(1 for v in origin.values() if v == "previous"),
               "kept": sum(1 for v in origin.values() if v == "kept"),
               "from_sources": sorted(k for k, v in origin.items() if v not in ("previous", "kept")),
               "previous": str(previous)}
    if not missing:
        (target / "candidate.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (target / "installation.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("target", type=Path)
    parser.add_argument("candidate", type=Path, help="the new build's candidate.json")
    parser.add_argument("previous", type=Path, help="an installed earlier build (with its candidate.json)")
    parser.add_argument("sources", type=Path, nargs="*", help="further folders laid out like the package")
    args = parser.parse_args()
    receipt = install(args.target, json.loads(args.candidate.read_text()), args.previous, args.sources)
    print(json.dumps(receipt, indent=2))
    return 1 if receipt["missing"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
