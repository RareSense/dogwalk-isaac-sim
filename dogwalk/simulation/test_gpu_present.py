"""The GPU picture must equal the CPU picture: byte for byte with RTX's own colour, within one level with the
release's grade, fog and glow. Needs NVIDIA Warp: the Isaac Sim Python on the RTX laptop (CUDA), or warp-lang in
the project's .venv (Warp's CPU device); skipped elsewhere.
Run from dogwalk-robotics: python -m unittest simulation/test_gpu_present.py"""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import warp as wp
except ImportError:
    wp = None

from simulation.picture_compose import composite, depth_threshold, fade_compose

H, W = 72, 128


def frame(seed):
    rng = np.random.default_rng(seed)
    fg = rng.integers(0, 256, (H, W, 4), dtype=np.uint8)
    bg = rng.integers(0, 256, (H, W, 4), dtype=np.uint8)
    raw = rng.uniform(0.0, 12.0, (H, W)).astype(np.float32)
    far = raw + rng.uniform(-1.0, 4.0, (H, W)).astype(np.float32)
    # Edge cases the renderer produces: no hit (inf), invalid (NaN, 0) and a surface seen by both passes.
    raw[0, :8] = [0.0, np.nan, np.inf, 3.0, 3.0, 3.0, 3.0, 3.0]
    far[0, :8] = [5.0, 5.0, 5.0, np.inf, np.nan, 3.0 + 0.02, 3.0 + 0.021, 3.0]
    ui = rng.integers(0, 256, (H, W, 4), dtype=np.uint8)
    ui[: H // 3, :, 3] = 0
    ui[H // 3: 2 * H // 3, :, 3] = 255
    return fg, raw, bg, far, ui


@unittest.skipIf(wp is None, "NVIDIA Warp is not installed")
class GpuMatchesCpuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wp.init()
        cls.device = "cuda:0" if wp.is_cuda_available() else "cpu"
        from simulation.gpu_present import GpuPresenter
        cls.presenter = GpuPresenter((W, H), depth_threshold(W, H), device=cls.device)
        cls.threshold = depth_threshold(W, H)

    def cpu(self, fg, raw, bg, far, ui, use_fade):
        color = fade_compose(fg, raw, bg, far, self.threshold)[0] if use_fade else fg
        return composite(color, (W, H, ui.tobytes()))[2]

    def gpu(self, fg, raw, bg, far, ui, use_fade):
        put = lambda a, t: wp.array(a, dtype=t, device=self.device)
        out = self.presenter.compose(put(fg, wp.uint8), put(raw, wp.float32), ui.tobytes(),
                                     put(bg, wp.uint8) if use_fade else None,
                                     put(far, wp.float32) if use_fade else None)
        return self.presenter.to_host(out)

    def test_with_and_without_the_cutaway_pass(self):
        for seed in range(4):
            for use_fade in (True, False):
                data = frame(seed)
                with self.subTest(seed=seed, use_fade=use_fade):
                    self.assertEqual(self.gpu(*data, use_fade), self.cpu(*data, use_fade))

    def test_the_background_comes_out_on_both_paths(self):
        fg, raw, bg, far, ui = frame(7)
        background = np.array([38, 6, 12], np.uint8)
        cpu = composite(fg, (W, H, ui.tobytes()), background)[2]
        put = lambda a, t: wp.array(a, dtype=t, device=self.device)
        gpu = self.presenter.to_host(self.presenter.compose(put(fg, wp.uint8), put(raw, wp.float32), ui.tobytes(),
                                                            background=background))
        self.assertEqual(gpu, cpu)
        self.assertNotEqual(cpu, composite(fg, (W, H, ui.tobytes()))[2])     # the background did change the picture

    def test_agreement_uses_the_tolerance_but_equal_stays_exact(self):
        from simulation.gpu_present import matches_cpu
        a = np.full((2, 2, 4), 100, np.uint8)
        b = a.copy()
        b[0, 0, 1] = 101
        self.assertEqual((matches_cpu(a.tobytes(), b.tobytes())["agree"], matches_cpu(a.tobytes(), b.tobytes(), 1)["agree"]),
                         (False, True))
        self.assertFalse(matches_cpu(a.tobytes(), b.tobytes(), 1)["equal"])
        self.assertFalse(matches_cpu(a.tobytes(), b.tobytes()[:-4], 1)["agree"])

    def test_uniform_interface_alpha_takes_the_cpu_shortcuts(self):
        fg, raw, bg, far, ui = frame(9)
        for alpha in (0, 255):
            ui[:, :, 3] = alpha
            with self.subTest(alpha=alpha):
                self.assertEqual(self.gpu(fg, raw, bg, far, ui, True), self.cpu(fg, raw, bg, far, ui, True))


@unittest.skipIf(wp is None, "NVIDIA Warp is not installed")
class GradedGpuMatchesCpuTest(unittest.TestCase):
    """The release's grade on linear colour: GPU (float32) against the CPU reference (float64)."""

    def test_graded_pictures_agree_to_one_level_with_and_without_fog(self):
        from simulation.gpu_present import GpuPresenter
        from simulation.picture_compose import ReleaseGrade, load_color_lut
        # The game's source on the Mac; a native player folder ships the texture in data/.
        root = Path(__file__).resolve().parents[1]
        lut = next((p for p in (root / ".source/assets/textures/lut_world_01.png", root / "data/lut_world_01.png")
                    if p.is_file()), None)
        if lut is None:
            self.skipTest("the release's colour-correction texture is not here")
        wp.init()
        device = "cuda:0" if wp.is_cuda_available() else "cpu"
        cube = load_color_lut(lut)
        rng = np.random.default_rng(3)
        fg, raw, bg, far, ui = frame(5)
        hdr_fg = rng.uniform(0, 60, (H, W, 4)).astype(np.float16)   # half floats, as HdrColor delivers
        hdr_bg = rng.uniform(0, 60, (H, W, 4)).astype(np.float16)
        threshold = depth_threshold(W, H)
        put = lambda a, t: wp.array(a, dtype=t, device=device)
        for fog in (False, True):
            with self.subTest(fog=fog):
                grade = ReleaseGrade(cube, 2.0 ** -4, fog=fog)
                presenter = GpuPresenter((W, H), threshold, device=device, grade=grade)
                out = presenter.compose(put(hdr_fg, wp.float16), put(raw, wp.float32), ui.tobytes(),
                                        put(hdr_bg, wp.float16), put(far, wp.float32))
                gpu = np.frombuffer(presenter.to_host(out), np.uint8).reshape(H, W, 4).astype(int)
                linear, depth = fade_compose(hdr_fg.astype(np.float32), raw, hdr_bg.astype(np.float32), far, threshold)
                cpu = np.frombuffer(composite(grade.apply(linear, depth), (W, H, ui.tobytes()))[2], np.uint8)
                cpu = cpu.reshape(H, W, 4).astype(int)
                self.assertLessEqual(int(np.abs(gpu - cpu).max()), 1)

    def test_depth_of_field_agrees_with_the_cpu_reference(self):
        from simulation.gpu_present import GpuPresenter
        from simulation.picture_compose import ReleaseGrade, load_color_lut
        root = Path(__file__).resolve().parents[1]
        lut = next((p for p in (root / ".source/assets/textures/lut_world_01.png", root / "data/lut_world_01.png")
                    if p.is_file()), None)
        if lut is None:
            self.skipTest("the release's colour-correction texture is not here")
        wp.init()
        device = "cuda:0" if wp.is_cuda_available() else "cpu"
        rng = np.random.default_rng(9)
        fg, raw, bg, far, ui = frame(7)          # depths 0-12 m: much of the picture is in front of the near distance
        patches = np.repeat(np.repeat(rng.uniform(0, 80, (H // 8, W // 8, 4)), 8, 0), 8, 1)
        hdr_fg = (patches + rng.uniform(0, 5, (H, W, 4))).astype(np.float16)
        hdr_bg = rng.uniform(0, 60, (H, W, 4)).astype(np.float16)
        threshold = depth_threshold(W, H)
        put = lambda a, t: wp.array(a, dtype=t, device=device)
        for glow in (False, True):
            with self.subTest(glow=glow):
                grade = ReleaseGrade(load_color_lut(lut), 2.0 ** -4, glow=glow, dof=True)
                presenter = GpuPresenter((W, H), threshold, device=device, grade=grade)
                out = presenter.compose(put(hdr_fg, wp.float16), put(raw, wp.float32), ui.tobytes(),
                                        put(hdr_bg, wp.float16), put(far, wp.float32), near=8.0)
                gpu = np.frombuffer(presenter.to_host(out), np.uint8).reshape(H, W, 4).astype(int)
                linear, depth = fade_compose(hdr_fg.astype(np.float32), raw, hdr_bg.astype(np.float32), far, threshold)
                cpu = composite(grade.apply(linear, depth, near=8.0), (W, H, ui.tobytes()))[2]
                cpu = np.frombuffer(cpu, np.uint8).reshape(H, W, 4).astype(int)
                self.assertLessEqual(int(np.abs(gpu - cpu).max()), 1)
                sharp = composite(ReleaseGrade(grade.cube, grade.exposure, glow=glow).apply(linear, depth), (W, H, ui.tobytes()))[2]
                self.assertGreater(int(np.abs(np.frombuffer(sharp, np.uint8).reshape(H, W, 4).astype(int) - cpu).max()), 8)

    def test_fxaa_agrees_with_the_cpu_reference(self):
        """The release's FXAA on the GPU (fxaa_pass) against release_fxaa.fxaa, with and without glow and depth of
        field, and nothing changed when the game has it off."""
        from simulation.gpu_present import GpuPresenter
        from simulation.picture_compose import ReleaseGrade, load_color_lut
        root = Path(__file__).resolve().parents[1]
        lut = next((p for p in (root / ".source/assets/textures/lut_world_01.png", root / "data/lut_world_01.png")
                    if p.is_file()), None)
        if lut is None:
            self.skipTest("the release's colour-correction texture is not here")
        wp.init()
        device = "cuda:0" if wp.is_cuda_available() else "cpu"
        rng = np.random.default_rng(11)
        fg, raw, bg, far, ui = frame(5)
        y, x = np.mgrid[0:H, 0:W]
        edges = (((x - 0.45 * y) % 17) < 8)[..., None] * 70.0      # hard diagonal edges for FXAA to soften
        hdr_fg = (edges + rng.uniform(0, 4, (H, W, 4))).astype(np.float16)
        hdr_bg = rng.uniform(0, 60, (H, W, 4)).astype(np.float16)
        threshold = depth_threshold(W, H)
        put = lambda a, t: wp.array(a, dtype=t, device=device)
        for glow, near in ((False, None), (True, None), (False, 8.0), (True, 8.0)):
            with self.subTest(glow=glow, near=near):
                grade = ReleaseGrade(load_color_lut(lut), 2.0 ** -4, glow=glow, dof=near is not None, fxaa=True)
                presenter = GpuPresenter((W, H), threshold, device=device, grade=grade)
                linear, depth = fade_compose(hdr_fg.astype(np.float32), raw, hdr_bg.astype(np.float32), far, threshold)
                results = {}
                for aa in (True, False):
                    out = presenter.compose(put(hdr_fg, wp.float16), put(raw, wp.float32), ui.tobytes(),
                                            put(hdr_bg, wp.float16), put(far, wp.float32), near=near, aa=aa)
                    gpu = np.frombuffer(presenter.to_host(out), np.uint8).reshape(H, W, 4).astype(int)
                    cpu = composite(grade.apply(linear, depth, near=near, aa=aa), (W, H, ui.tobytes()))[2]
                    results[aa] = np.frombuffer(cpu, np.uint8).reshape(H, W, 4).astype(int)
                    self.assertLessEqual(int(np.abs(gpu - results[aa]).max()), 1)
                self.assertGreater(int(np.abs(results[True] - results[False]).max()), 8)   # FXAA did change edges

    def test_glow_agrees_with_the_cpu_reference(self):
        from simulation.gpu_present import GpuPresenter
        from simulation.picture_compose import ReleaseGrade, load_color_lut
        root = Path(__file__).resolve().parents[1]
        lut = next((p for p in (root / ".source/assets/textures/lut_world_01.png", root / "data/lut_world_01.png")
                    if p.is_file()), None)
        if lut is None:
            self.skipTest("the release's colour-correction texture is not here")
        wp.init()
        device = "cuda:0" if wp.is_cuda_available() else "cpu"
        rng = np.random.default_rng(8)
        fg, raw, bg, far, ui = frame(6)
        # Smooth light with bright patches, so the glow levels carry real light above the threshold.
        patches = np.repeat(np.repeat(rng.uniform(0, 120, (H // 8, W // 8, 4)), 8, 0), 8, 1)
        hdr_fg = (patches + rng.uniform(0, 5, (H, W, 4))).astype(np.float16)
        hdr_bg = rng.uniform(0, 60, (H, W, 4)).astype(np.float16)
        threshold = depth_threshold(W, H)
        put = lambda a, t: wp.array(a, dtype=t, device=device)
        grade = ReleaseGrade(load_color_lut(lut), 2.0 ** -4, fog=True, glow=True)
        presenter = GpuPresenter((W, H), threshold, device=device, grade=grade)
        out = presenter.compose(put(hdr_fg, wp.float16), put(raw, wp.float32), ui.tobytes(),
                                put(hdr_bg, wp.float16), put(far, wp.float32))
        gpu = np.frombuffer(presenter.to_host(out), np.uint8).reshape(H, W, 4).astype(int)
        linear, depth = fade_compose(hdr_fg.astype(np.float32), raw, hdr_bg.astype(np.float32), far, threshold)
        cpu = np.frombuffer(composite(grade.apply(linear, depth), (W, H, ui.tobytes()))[2], np.uint8).reshape(H, W, 4).astype(int)
        self.assertLessEqual(int(np.abs(gpu - cpu).max()), 1)
        # The glow must actually show: without it the picture differs.
        plain = ReleaseGrade(grade.cube, grade.exposure, fog=True)
        no_glow = np.frombuffer(composite(plain.apply(linear, depth), (W, H, ui.tobytes()))[2], np.uint8).reshape(H, W, 4).astype(int)
        self.assertGreater(np.abs(no_glow - cpu).mean(), 0.5)


if __name__ == "__main__":
    unittest.main()
