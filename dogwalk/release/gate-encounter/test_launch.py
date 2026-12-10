"""Unit tests for the gate encounter's launcher. Run from its folder: python -m unittest test_launch.py"""
import hashlib
import tempfile
import zipfile
from pathlib import Path
import unittest
from unittest import mock

import launch

GAME = b"the released game file"
RELEASES = {hashlib.sha256(GAME).hexdigest()}


class InstallPackTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.target = self.folder / "player" / "DOGWALK.pck"
        self.target.parent.mkdir()
        patch = mock.patch.object(launch, "RELEASES", RELEASES)
        patch.start()
        self.addCleanup(patch.stop)

    def download(self, content=GAME):
        """A zip laid out like Blender Studio's Windows download: a folder holding dogwalk.exe and dogwalk.pck."""
        path = self.folder / "dogwalk-windows-v1.0.4.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("dogwalk-windows-v1.0.4/dogwalk.exe", b"runner")
            archive.writestr("dogwalk-windows-v1.0.4/dogwalk.pck", content)
        return path

    def test_from_the_downloaded_zip(self):
        launch.install_pack(self.download(), self.target)
        self.assertEqual(self.target.read_bytes(), GAME)

    def test_from_the_unpacked_folder_or_the_file_itself(self):
        with zipfile.ZipFile(self.download()) as archive:
            archive.extractall(self.folder / "unpacked")
        launch.install_pack(self.folder / "unpacked", self.target)
        self.assertEqual(self.target.read_bytes(), GAME)
        self.target.unlink()
        launch.install_pack(self.folder / "unpacked" / "dogwalk-windows-v1.0.4" / "dogwalk.pck", self.target)
        self.assertEqual(self.target.read_bytes(), GAME)

    def test_from_the_macos_app(self):
        game = self.folder / "DogWalk.app" / "Contents" / "Resources" / "DOGWALK.pck"
        game.parent.mkdir(parents=True)
        game.write_bytes(GAME)
        launch.install_pack(self.folder / "DogWalk.app", self.target)
        self.assertEqual(self.target.read_bytes(), GAME)

    def test_another_file_is_refused_and_nothing_is_left_behind(self):
        with self.assertRaises(launch.NotTheRelease):
            launch.install_pack(self.download(b"a different game file"), self.target)
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_a_zip_or_folder_without_the_game_file_says_so(self):
        empty = self.folder / "other.zip"
        with zipfile.ZipFile(empty, "w") as archive:
            archive.writestr("readme.txt", b"")
        for given in (empty, self.folder / "player", self.folder / "missing.pck"):
            with self.assertRaises(FileNotFoundError):
                launch.install_pack(given, self.target)


if __name__ == "__main__":
    unittest.main()
