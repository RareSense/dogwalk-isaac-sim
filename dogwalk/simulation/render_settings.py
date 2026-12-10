"""The Kit settings that set the real-time path tracer's cost and quality in Isaac Sim 6.2.

omni.rtx.settings.core's real-time path-tracing panel (rtpt_widgets.py) names them, and isaacsim.exp.base.kit sets
the DLSS mode (0, Performance). The native player (native-result.json `rtx_render_settings`) and the look study
(study.json `rtx_settings`) record their values, so every speed or look result says what it rendered with. Both
tools change them with --setting KEY=VALUE.
"""
from __future__ import annotations

COST_SETTINGS = (
    "/rtx/rendermode",
    "/rtx/post/dlss/execMode",                        # 0 Performance, 1 Balanced, 2 Quality, 3 Auto
    "/rtx/rtpt/maxBounces",
    "/rtx/rtpt/maxSpecularAndTransmissionBounces",
    "/rtx/rtpt/maxVolumeBounces",
    "/rtx/indirectDiffuse/enabled",                   # global illumination
    "/rtx/pathtracing/fractionalCutoutOpacity",       # partial opacity read as presence and sampled (alpha-blend-like)
    "/rtx/rtpt/cached/enabled",                       # reuse cached path-tracing results: faster, less accurate
    "/rtx/rtpt/lightcache/cached/enabled",            # many-light sampling
    "/rtx/rtpt/maxRoughness",                         # above it a surface takes the rough (cheaper) path
    "/rtx/rtpt/rtCompatibility",
    "/app/renderer/resolution/width",
    "/app/renderer/resolution/height",
)


def current(settings=None) -> dict:
    """Each of COST_SETTINGS with its value now. Needs Kit, unless `settings` (anything with .get(key)) is given."""
    if settings is None:
        import carb
        settings = carb.settings.get_settings()
    return {key: settings.get(key) for key in COST_SETTINGS}
