"""Picture-difference measures shared by the reference measurements and the art checks.

All measures work on 8-bit RGB images of equal size and report errors on the 0-255 scale, the
scale used throughout the DOGWALK checklist ("average colour error on a 255-point scale").
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

VISIBLE_ERROR = 16  # a per-pixel mean channel error above this is plainly visible side by side


def load_rgb(path: Path) -> np.ndarray:
    """Load an image as an (H, W, 3) float32 array on the 0-255 scale, dropping any alpha."""
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float32)


def difference(a: np.ndarray, b: np.ndarray) -> dict:
    """Compare two equally sized RGB arrays.

    mean_abs: mean absolute channel error over all pixels.
    p95: 95th percentile of the per-pixel mean channel error (how bad the worst 5% of pixels are).
    visible_share: fraction of pixels whose mean channel error exceeds VISIBLE_ERROR.
    """
    if a.shape != b.shape:
        raise ValueError(f"Image sizes differ: {a.shape} vs {b.shape}")
    per_pixel = np.abs(a - b).mean(axis=2)
    return {"mean_abs": round(float(per_pixel.mean()), 3),
            "p95": round(float(np.percentile(per_pixel, 95)), 3),
            "visible_share": round(float((per_pixel > VISIBLE_ERROR).mean()), 5)}
