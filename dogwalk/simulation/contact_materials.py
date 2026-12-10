"""Contact (physics) materials shared by the scene build and the live story runtime.

The coefficients are effective values assumed for these simulated surfaces, not physical measurements:
(static friction, dynamic friction, restitution) per kind. The released game has no friction model for
these objects; the ground surfaces (snow, ice, road) carry their own measured values from export_world.py.
"""
from __future__ import annotations

from pxr import UsdPhysics, UsdShade

CONTACT = {"wood": (.60, .45, .10), "stone": (.75, .60, .05), "plastic": (.52, .40, .12),
           "metal": (.48, .32, .10), "felt": (.65, .50, .60)}
STAGE_MATERIALS = "/World/Materials"


def contact_material(stage, path: str, kind: str) -> UsdShade.Material:
    """Define (or redefine) the contact material of `kind` at `path`."""
    mat = UsdShade.Material.Define(stage, path)
    material = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
    static, dynamic, bounce = CONTACT[kind]
    material.CreateStaticFrictionAttr(static)
    material.CreateDynamicFrictionAttr(dynamic)
    material.CreateRestitutionAttr(bounce)
    mat.GetPrim().SetCustomDataByKey("provenance", "Assumed effective " + kind + " contact parameters")
    return mat


def stage_material(stage, kind: str) -> UsdShade.Material:
    """The stage's shared contact material of `kind`, defined in the edit target if the stage lacks it.

    The simulation scene defines these while building; the playable edition's stage does not, so the
    live runtime adds what it needs at run time (in its own session layer).
    """
    path = f"{STAGE_MATERIALS}/{kind}"
    existing = UsdShade.Material.Get(stage, path)
    if existing and existing.GetPrim().HasAPI(UsdPhysics.MaterialAPI):
        return existing
    return contact_material(stage, path, kind)
