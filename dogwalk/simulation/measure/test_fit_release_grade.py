"""The exposure fit recovers a known exposure and picks the model that made the pictures.
Run from dogwalk-robotics: python -m unittest simulation/measure/test_fit_release_grade.py"""
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from simulation.measure.fit_release_grade import fit  # noqa: E402
from simulation.picture_compose import release_post  # noqa: E402

H, W = 48, 64


def identity_lut(path: Path, n: int = 9) -> None:
    """A colour-correction texture that changes nothing, in the release's layout (slices side by side)."""
    axis = np.linspace(0, 1, n)
    image = np.zeros((n, n * n, 3))
    for b in range(n):
        g, r = np.meshgrid(axis, axis, indexing="ij")
        image[:, b * n:(b + 1) * n] = np.stack([r, g, np.full_like(r, axis[b])], -1)
    Image.fromarray(np.round(image * 255).astype(np.uint8)).save(path)


class FitTest(unittest.TestCase):
    def test_recovers_the_exposure_and_the_model(self):
        rng = np.random.default_rng(4)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("out", "release", "masks"):
                (root / name).mkdir()
            lut = root / "lut.png"
            identity_lut(lut)
            from simulation.picture_compose import load_color_lut
            cube = load_color_lut(lut)
            for view in ("east-walk-08", "south-walk-08"):
                # Smooth light with a few bright patches, so the glow matters; depth from 2 to 60 m.
                base = np.repeat(np.repeat(rng.uniform(1, 40, (H // 8, W // 8, 3)), 8, 0), 8, 1)
                depth = np.broadcast_to(np.linspace(60, 2, H)[:, None], (H, W)).astype(np.float32)
                np.save(root / "out" / f"sky-1-{view}-hdr.npy", base.astype(np.float16))
                np.save(root / "out" / f"sky-1-{view}-depth.npy", depth.astype(np.float16))
                Image.fromarray(np.zeros((H, W, 3), np.uint8)).save(root / "out" / f"sky-1-{view}.png")
                truth = release_post(base.astype(np.float16).astype(np.float32), cube, 2.0 ** -3,
                                     depth=depth.astype(np.float16).astype(np.float32), glow=True)
                Image.fromarray(truth).save(root / "release" / f"released-{view}.png")
                Image.fromarray(np.full((H, W), 255, np.uint8)).save(root / "masks" / f"{view}.png")
            report = fit(root / "out", root / "release", root / "masks", lut)["sky-1"]
            self.assertEqual(report["best_model"], "grade+fog+glow")
            best = report["models"]["grade+fog+glow"]
            self.assertEqual(best["exposure_stops"], -3.0)
            self.assertLess(best["mean"]["frame"], 0.01)
            self.assertGreater(report["models"]["grade"]["mean"]["frame"], best["mean"]["frame"])
            self.assertTrue((root / "out" / "sky-1-east-walk-08-graded.png").is_file())


class CompareTest(unittest.TestCase):
    def test_the_study_closer_to_the_release_scores_lower_on_shared_views(self):
        from simulation.measure.fit_release_grade import compare_studies
        from simulation.picture_compose import load_color_lut
        rng = np.random.default_rng(8)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            exact, noisy, release = root / "exact", root / "noisy", root / "release"
            for path in (exact, noisy, release):
                path.mkdir()
            lut = root / "lut.png"
            identity_lut(lut)
            cube = load_color_lut(lut)
            for view in ("east-bank-a-180", "west-bridge-480"):
                hdr = np.repeat(np.repeat(rng.uniform(0, 0.3, (H // 8, W // 8, 3)), 8, 0), 8, 1).astype(np.float16)
                Image.fromarray(release_post(hdr.astype(np.float32), cube, 2.0 ** 0.75)).save(release / f"{view}.png")
                np.save(exact / f"installed-{view}-hdr.npy", hdr)
                np.save(noisy / f"installed-{view}-hdr.npy", (hdr * rng.uniform(0.6, 1.4, hdr.shape)).astype(np.float16))
            np.save(exact / "installed-south-walk-08-hdr.npy", hdr)        # only one study has it: left out
            failed = root / "failed"                                      # a study whose run rendered nothing
            failed.mkdir()
            report = compare_studies([exact, noisy, failed], release, lut, fixed_stops=0.75)
            self.assertEqual(report["views"], ["east-bank-a-180", "west-bridge-480"])
            self.assertEqual(report["without_renders"], [str(failed)])
            studies = report["studies"]
            self.assertEqual(sorted(studies), sorted([str(exact), str(noisy)]))
            self.assertEqual(studies[str(exact)]["views"], 2)
            self.assertEqual(studies[str(exact)]["exposure_stops"], 0.75)
            self.assertLess(studies[str(exact)]["fixed"]["frame"], 0.6)       # rounding to 8 bits only
            self.assertGreater(studies[str(noisy)]["fixed"]["frame"], studies[str(exact)]["fixed"]["frame"] + 2)

    def test_an_empty_comparison_is_an_error_not_a_result(self):
        from simulation.measure.fit_release_grade import compare_studies, fit_lights
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lut = root / "lut.png"
            identity_lut(lut)
            for name in ("a", "b"):
                (root / name).mkdir()
            with self.assertRaises(ValueError):                           # no study rendered anything
                compare_studies([root / "a", root / "b"], root, lut)
            np.save(root / "a" / "installed-east-bank-a-180-hdr.npy", np.zeros((H, W, 3), np.float16))
            np.save(root / "b" / "installed-west-bridge-480-hdr.npy", np.zeros((H, W, 3), np.float16))
            with self.assertRaises(ValueError):                           # renders, but no view in common
                compare_studies([root / "a", root / "b"], root, lut)
            with self.assertRaises(ValueError):                           # no light renders to fit
                fit_lights(root / "a", root, lut)


class LightFitTest(unittest.TestCase):
    def test_recovers_the_light_weights_and_exposure(self):
        from simulation.measure.fit_release_grade import LIGHTS, fit_lights
        from simulation.picture_compose import load_color_lut
        rng = np.random.default_rng(6)
        truth = dict(zip(LIGHTS, (1.0, 0.5, 2.0, 1.0, 0.5)))
        with tempfile.TemporaryDirectory() as folder:
            out, release = Path(folder) / "out", Path(folder) / "release"
            out.mkdir()
            release.mkdir()
            lut = Path(folder) / "lut.png"
            identity_lut(lut)
            cube = load_color_lut(lut)
            for view in ("east-bank-a-180", "west-bridge-480"):
                dark = np.full((H, W, 3), 0.05, np.float32)
                np.save(out / f"dark-{view}-hdr.npy", dark.astype(np.float16))
                total, even = dark.copy(), dark.copy()
                for light in LIGHTS:
                    # Light in the range a scene has, so the tone mapping does not saturate it.
                    part = np.repeat(np.repeat(rng.uniform(0, 0.3, (H // 8, W // 8, 3)), 8, 0), 8, 1).astype(np.float16)
                    np.save(out / f"only-{light}-{view}-hdr.npy", (dark + part.astype(np.float32)).astype(np.float16))
                    total += truth[light] * part.astype(np.float32)
                    even += part.astype(np.float32)
                for variant in ("installed", "release-colours"):   # the stage's own, wrong, even balance
                    np.save(out / f"{variant}-{view}-hdr.npy", even.astype(np.float16))
                Image.fromarray(release_post(total, cube, 2.0 ** 1)).save(release / f"{view}.png")
            report = fit_lights(out, release, lut)
            balanced = report["balanced"]
            # The search moves in quarter stops, and 8-bit pictures leave small changes unseen: within a step.
            self.assertLessEqual(abs(balanced["exposure_stops"] - 1.0), 0.25)
            for light, weight in truth.items():
                self.assertLessEqual(abs(np.log2(balanced["weights"][light] / weight)), 0.26, light)   # weights are rounded
            self.assertLess(balanced["frame"], 1.0)
            self.assertLess(balanced["frame"], report["installed"]["frame"])
            self.assertTrue((out / "balanced-east-bank-a-180-graded.png").is_file())


class RunFitTest(unittest.TestCase):
    def test_a_graded_check_run_is_fitted_without_the_interface(self):
        from simulation.measure.fit_release_grade import fit_views, load_run
        from simulation.picture_compose import load_color_lut
        rng = np.random.default_rng(5)
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            lut = run / "lut.png"
            identity_lut(lut)
            cube = load_color_lut(lut)
            menu = np.full((H, W), 255, np.uint8)                 # a full-screen menu: skipped, not fitted
            np.save(run / "000009-main_menu-hdr.npy", np.zeros((H, W, 3), np.float16))
            np.save(run / "000009-main_menu-depth.npy", np.zeros((H, W), np.float32))
            Image.fromarray(menu).save(run / "000009-main_menu-ui-alpha.png")
            Image.fromarray(np.zeros((H, W, 3), np.uint8)).save(run / "000009-main_menu-source.png")
            for stem in ("000600-gameplay", "001200-gameplay"):
                base = np.repeat(np.repeat(rng.uniform(1, 40, (H // 8, W // 8, 3)), 8, 0), 8, 1).astype(np.float16)
                depth = np.full((H, W), 12.0, np.float32)
                truth = release_post(base.astype(np.float32), cube, 2.0 ** -2)
                ui = np.zeros((H, W), np.uint8)
                ui[:10, :20] = 255                      # an interface panel the release draws over its picture
                truth[ui > 0] = 255
                np.save(run / f"{stem}-hdr.npy", base)
                np.save(run / f"{stem}-depth.npy", depth)
                Image.fromarray(ui).save(run / f"{stem}-ui-alpha.png")
                Image.fromarray(truth).save(run / f"{stem}-source.png")
            report = fit_views(load_run(run), lut, run)["run"]
            grade = report["models"]["grade"]
            self.assertEqual(grade["exposure_stops"], -2.0)
            self.assertLess(grade["mean"]["frame"], 1.0)   # half-size means of a blocky picture stay close
            self.assertIsNone(grade["mean"]["water"])
            self.assertEqual(sorted(grade["views"]), ["000600-gameplay", "001200-gameplay"])


if __name__ == "__main__":
    unittest.main()
