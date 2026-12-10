"""Unit tests for install_candidate. Run from dogwalk-robotics: python -m unittest simulation/test_install_candidate.py"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.install_candidate import build_id, install  # noqa: E402


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest(files: dict) -> dict:
    hashes = {name: digest(data) for name, data in files.items()}
    return {"build_id": build_id(hashes), "release": "DOGWALK v1.0.4", "sha256": hashes}


def lay_out(root: Path, files: dict) -> None:
    for name, data in files.items():
        path = root.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        old = {"DOGWALK.pck": b"pack", "simulation/a.py": b"old a", "data/b.json": b"b"}
        self.previous = self.root / "previous"
        lay_out(self.previous, old)
        (self.previous / "candidate.json").write_text(json.dumps(manifest(old)))
        self.perf = self.root / "perf"
        lay_out(self.perf, {"simulation/a.py": b"new a", "data/c.png": b"stale c"})
        self.new = {"DOGWALK.pck": b"pack", "simulation/a.py": b"new a", "data/b.json": b"b", "data/c.png": b"c"}
        self.record = manifest(self.new)
        self.target = self.root / self.record["build_id"][:12]

    def tearDown(self):
        self.folder.cleanup()

    def test_members_come_from_the_previous_build_or_a_matching_source_and_wrong_copies_are_missing(self):
        receipt = install(self.target, self.record, self.previous, [self.perf])
        self.assertEqual(receipt["missing"], ["data/c.png"])          # the perf copy's c.png has other bytes
        self.assertEqual(receipt["from_sources"], ["simulation/a.py"])
        self.assertEqual(receipt["from_previous"], 2)
        self.assertFalse((self.target / "candidate.json").exists())   # not a candidate until complete
        self.assertEqual((self.perf / "data/c.png").read_bytes(), b"stale c")  # sources are never changed

    def test_a_rerun_after_the_upload_completes_the_build_and_links_the_pack(self):
        install(self.target, self.record, self.previous, [self.perf])
        upload = self.root / "upload"
        lay_out(upload, {"data/c.png": b"c"})
        receipt = install(self.target, self.record, self.previous, [self.perf, upload])
        self.assertEqual((receipt["missing"], receipt["kept"]), ([], 3))
        self.assertEqual(json.loads((self.target / "candidate.json").read_text()), self.record)
        self.assertTrue((self.target / "DOGWALK.pck").samefile(self.previous / "DOGWALK.pck"))
        self.assertFalse((self.target / "simulation/a.py").samefile(self.perf / "simulation/a.py"))

    def test_a_target_not_named_after_the_build_is_refused(self):
        with self.assertRaises(ValueError):
            install(self.root / "elsewhere", self.record, self.previous, [self.perf])


if __name__ == "__main__":
    unittest.main()
