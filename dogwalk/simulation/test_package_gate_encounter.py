"""Unit tests for package_gate_encounter. Run from dogwalk-robotics: python -m unittest simulation/test_package_gate_encounter.py"""
import json
import sys
import tempfile
from pathlib import Path
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.package_gate_encounter import TOP, code_sources, package  # noqa: E402


def write(path: Path, content: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


class PackageTest(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.code, self.assets, self.archive = folder / "repo" / "dogwalk", folder / "assets", folder / "out.zip"
        for path, _ in code_sources(self.code):
            write(path)
        for name in ("Play the gate encounter.cmd", "launch.py", "README.md", "test_launch.py"):
            write(self.code / "release" / "gate-encounter" / name)
        for name in ("LICENSE", "NOTICE.md"):
            write(self.code.parent / name)
        write(self.code / "simulation" / "release-grade.json", b"the public copy")
        for name in ("runtime/dogwalk_runtime.dll", "data/lut_world_01.png", "data/logo_letters.png",
                     "data/logo_cardboard_edge.png", "DOGWALK-Simulation/DOGWALK-Simulation.usda",
                     "DOGWALK-Simulation/README.txt", "DOGWALK-Simulation/upstream-license.md",
                     "DOGWALK-Simulation/robots/jackal/LICENSE", "DOGWALK-Simulation/textures/README.txt",
                     "data/release-grade.json"):
            write(self.assets / name)

    def names(self):
        with ZipFile(self.archive) as archive:
            return {n[len(TOP):] for n in archive.namelist()}

    def test_the_player_launcher_scene_and_licences_go_in(self):
        result = package(self.code, self.assets, self.archive)
        names = self.names()
        for name in ("simulation/run_native_gameplay.py", "simulation/gate-checkpoint.save", "host/engine.py",
                     "controllers/gate_blocker.py", "Play the gate encounter.cmd", "launch.py", "README.md",
                     "runtime/dogwalk_runtime.dll", "data/lut_world_01.png", "DOGWALK-Simulation/DOGWALK-Simulation.usda",
                     "DOGWALK-Simulation/robots/jackal/LICENSE", "DOGWALK-Simulation/textures/README.txt",
                     "licences/DOGWALK.md", "licences/LICENSE.txt", "licences/NOTICE.md", "candidate.json"):
            self.assertIn(name, names)
        self.assertEqual(result["members"], len(names))
        self.assertEqual(self.archive.with_name("out.zip.sha256").read_text().split()[0], result["sha256"])

    def test_the_game_file_its_logos_the_scene_viewer_and_tests_stay_out(self):
        package(self.code, self.assets, self.archive)
        names = self.names()
        for name in ("DOGWALK.pck", "data/logo_letters.png", "data/logo_cardboard_edge.png",
                     "DOGWALK-Simulation/README.txt", "DOGWALK-Simulation/upstream-license.md", "test_launch.py"):
            self.assertNotIn(name, names)

    def test_data_the_package_copies_from_the_code_is_the_codes(self):
        package(self.code, self.assets, self.archive)
        with ZipFile(self.archive) as archive:
            self.assertEqual(archive.read(TOP + "data/release-grade.json"), b"the public copy")

    def test_the_manifest_hashes_every_member(self):
        result = package(self.code, self.assets, self.archive)
        with ZipFile(self.archive) as archive:
            record = json.loads(archive.read(TOP + "candidate.json"))
        self.assertEqual(set(record["sha256"]), self.names() - {"candidate.json"})
        self.assertEqual(record["build_id"], result["build_id"])

    def test_a_path_on_the_building_machine_stops_it(self):
        write(self.assets / "DOGWALK-Simulation/DOGWALK-Simulation.usda", b"asset = @C:\\Users\\someone\\scene.usdc@")
        with self.assertRaisesRegex(ValueError, "DOGWALK-Simulation.usda"):
            package(self.code, self.assets, self.archive)
        self.assertFalse(self.archive.exists())

    def test_a_missing_file_is_named(self):
        (self.code / "simulation" / "gate_encounter.py").unlink()
        with self.assertRaisesRegex(FileNotFoundError, "gate_encounter.py"):
            package(self.code, self.assets, self.archive)


if __name__ == "__main__":
    unittest.main()
