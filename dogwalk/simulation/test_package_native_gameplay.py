"""The native gameplay package carries every local module its scripts import.
Run from dogwalk-robotics: python -m unittest simulation/test_package_native_gameplay.py"""
import ast
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "simulation"))


def local_imports(path: Path) -> set[str]:
    """Candidate-relative files of the repository's own modules that `path` imports (anywhere in it)."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module]
        else:
            continue
        for name in names:
            parts = name.split(".")
            if parts[0] == "simulation":
                options = ["simulation/" + "/".join(parts[1:]) + ".py"]
            else:   # the player puts the package root, its simulation folder and host/ on the path
                options = [name.replace(".", "/") + ".py", "simulation/" + name.replace(".", "/") + ".py"]
            found.update(option for option in options if (ROOT / option).is_file())
    return found


class PackageTest(unittest.TestCase):
    def test_every_local_module_a_packaged_script_imports_is_packaged(self):
        import package_native_gameplay
        members = {key: path for path, key in package_native_gameplay.sources()}
        missing = {}
        for key, path in members.items():
            if key.endswith(".py"):
                for module in local_imports(Path(path)) - members.keys():
                    missing.setdefault(module, []).append(key)
        self.assertEqual(missing, {}, "imported by packaged scripts but not packaged (12-09: release_dof, render_settings)")


if __name__ == "__main__":
    unittest.main()
