"""Verify a clean installation of the Windows candidate, including both USD entry points."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import tempfile
from zipfile import ZipFile

from pxr import Sdf, Usd, UsdUtils

from package_native_gameplay import REFERENCE_SHA


def checksum(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def check(archive_path):
    with tempfile.TemporaryDirectory(prefix="dogwalk-clean-") as tmp, ZipFile(archive_path) as archive:
        root=Path(tmp).resolve()
        names=archive.namelist()
        assert len(names)==len(set(names))
        for name in names:
            path=PurePosixPath(name)
            assert not path.is_absolute() and ".." not in path.parts and "\\" not in name and ":" not in name,name
        manifest=json.loads(archive.read("candidate.json"))
        assert set(names)==set(manifest["sha256"])|{"candidate.json"}
        archive.extractall(root)
        hashes={key:checksum(root/key) for key in sorted(manifest["sha256"])}
        assert hashes==manifest["sha256"] and hashes["DOGWALK.pck"]==REFERENCE_SHA
        ident=hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        assert ident==manifest["build_id"]
        stages={}
        entries=["DOGWALK-Simulation/DOGWALK-Simulation.usda","DOGWALK-Simulation/creek-preview/DOGWALK-Creek.usda"]
        pond="DOGWALK-Simulation/pond-preview/DOGWALK-World.usda"
        if pond in hashes:
            entries.append(pond)
        for relative in entries:
            target=root/relative
            layers,assets,missing=UsdUtils.ComputeAllDependencies(Sdf.AssetPath(str(target)))
            assert not missing,missing
            assert all(Path(layer.realPath).is_relative_to(root) for layer in layers)
            assert all(Path(asset).is_relative_to(root) for asset in assets)
            stage=Usd.Stage.Open(str(target))
            assert all(stage.GetPrimAtPath(p) for p in ("/World/SceneCamera","/World/CharacterContacts","/World/Environment","/World/Wildlife"))
            stages[relative]={"layers":len(layers),"other_assets":len(assets),"missing":list(missing)}
        assert all((root/key).is_file() for key in ("Open DOGWALK Native Gameplay.cmd","host/engine.py",
            "runtime/dogwalk_runtime.dll","simulation/native_gameplay.py","data/snow_particles.png"))
        return {"candidate":ident,"archive_bytes":archive_path.stat().st_size,"archive_sha256":checksum(archive_path),
                "checked_files":len(hashes),"release_pack_sha256":hashes["DOGWALK.pck"],
                "verified_by":"Clean extraction, independent file hashes and OpenUSD dependency resolution on macOS",
                "stages":stages}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    result=check(args.archive)
    args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(result)
