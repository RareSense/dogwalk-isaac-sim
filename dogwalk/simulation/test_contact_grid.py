"""Unit tests for contact_grid. Run from dogwalk-robotics: python -m unittest simulation/test_contact_grid.py"""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

from simulation.contact_grid import OneSidedMeshes, classify, compare, stage_point, triangle_distances  # noqa: E402

HEADER = {"cell_m": .5, "lift_m": .1, "actors": {"Dog": {"radius": .7, "heights": [.75], "shape": "sphere", "mask": 587}}}


def cell(x, z, solid=(), areas=()):
    return {"x": x, "z": z, "Dog": {"origin_y": 0.1, "solid": list(solid), "areas": list(areas)}}


class ContactGridTest(unittest.TestCase):
    def test_godot_up_is_stage_z(self):
        self.assertEqual(stage_point(1.0, 2.0, 3.0), (1.0, -3.0, 2.0))

    def test_only_static_world_counts_and_triggers_are_separate(self):
        solid, triggers = classify({"/World/Environment/tree/COL", "/World/GameCharacters/Dog/Body",
                                    "/World/Environment/creek/WaterVolumes/v0"}, lambda p: "WaterVolumes" in p)
        self.assertEqual((solid, triggers), ({"/World/Environment/tree/COL"}, {"/World/Environment/creek/WaterVolumes/v0"}))

    def test_cells_are_tallied_and_disagreements_listed_with_their_colliders(self):
        def overlap(radius, centre):
            self.assertEqual((radius, centre[2]), (.7, .85))  # the sphere stands at origin + its height
            x = centre[0]
            return {0.0: ["/World/Environment/rock"], 1.0: [], 2.0: ["/World/Environment/bush"], 3.0: []}[x]
        cells = [cell(0.0, 0.0, solid=["/root/World/rock"]), cell(1.0, 0.0),
                 cell(2.0, 0.0, areas=["/root/World/bush_area"]), cell(3.0, 0.0, solid=["/root/World/log"])]
        result = compare(HEADER, cells, overlap, lambda p: False)
        dog = result["actors"]["Dog"]
        self.assertEqual((dog["cells"], dog["agreement"], dog["isaac_only_blocked"], dog["release_only_blocked"]), (4, .5, 1, 1))
        kinds = {m["kind"]: m for m in result["mismatches"]}
        self.assertEqual(kinds["isaac_only_blocked"]["release_areas"], ["/root/World/bush_area"])  # a plant turned solid
        self.assertIn(("release /root/World/log", 1), result["most_frequent_disagreeing_colliders"])

    def test_a_solid_stops_only_characters_whose_mask_has_its_layer(self):
        header = {"cell_m": .5, "lift_m": .1, "actors": {
            "Dog": {"radius": .7, "heights": [.75], "mask": 587},          # layers 1, 2, 4, 7, 10
            "Child": {"radius": .35, "heights": [.6], "mask": 631}}}       # layers 1, 2, 3, 5, 6, 7, 10
        bush, wall = "/World/Environment/LI_bush_1/COL", "/World/Environment/LI_wall_1/COL"
        layers = {bush: 1 << 5, wall: 1 << 6}                              # release layers 6 and 7
        cells = [{"x": 0.0, "z": 0.0, "Dog": {"origin_y": 0., "solid": [], "areas": []},
                  "Child": {"origin_y": 0., "solid": ["/root/bush"], "areas": []}},
                 {"x": 1.0, "z": 0.0, "Dog": {"origin_y": 0., "solid": ["/root/wall"], "areas": []},
                  "Child": {"origin_y": 0., "solid": ["/root/wall"], "areas": []}}]
        result = compare(header, cells, lambda r, c: [bush] if c[0] == 0.0 else [wall], lambda p: False, layers.get)
        self.assertEqual(result["actors"]["Dog"]["agreement"], 1.0)        # the dog walks through the bush
        self.assertEqual(result["actors"]["Child"]["agreement"], 1.0)      # the bush stops Pinda
        unmarked = compare(header, cells, lambda r, c: [bush] if c[0] == 0.0 else [wall], lambda p: False)
        self.assertEqual(unmarked["actors"]["Dog"]["isaac_only_blocked"], 1)


    def test_a_different_solid_or_a_missing_trigger_does_not_pass_as_agreement(self):
        """Both kept 100% blocked-or-clear agreement before 2026-12-04."""
        rock = "/World/Environment/SE_world_0/LI_rock_big_3/COL_rock_1/Mesh_0"
        log = "/World/Environment/SE_world_0/LI_log_7/COL_log_2/Mesh_0"
        reeds = "/World/Environment/SE_world_0/LI_reeds_5/Area/Mesh_0"
        cells = [cell(0.0, 0.0, solid=["/root/Game/World/LI-rock_big-IMPORT"]),          # Isaac has a log there
                 cell(1.0, 0.0, areas=["/root/Game/World/LI-reeds-IMPORT"]),              # Isaac lost the trigger
                 cell(2.0, 0.0, solid=["/root/Game/World/LI-rock_big-IMPORT"])]          # agrees
        hits = {0.0: [log], 1.0: [], 2.0: [rock]}
        result = compare(HEADER, cells, lambda r, c: hits[c[0]], lambda p: p == reeds)["actors"]["Dog"]
        self.assertEqual(result["agreement"], 1.0)                      # blocked-or-clear alone sees nothing wrong
        self.assertEqual((result["identity_checked"], result["identity_agreement"]), (2, 0.5))
        self.assertEqual((result["area_checked"], result["area_agreement"]), (1, 0.0))
        with_trigger = compare(HEADER, cells, lambda r, c: hits[c[0]] if c[0] != 1.0 else [reeds], lambda p: p == reeds)
        self.assertEqual(with_trigger["actors"]["Dog"]["area_agreement"], 1.0)

    def test_areas_compare_path_by_path_under_each_characters_mask(self):
        bush, light, music = "/root/Game/World/LI-bush-IMPORT/BushArea", "/root/Game/World/Light/Zone", "/root/Game/World/Music/Zone"
        header = {"cell_m": .5, "lift_m": .1, "max_hits": 32,
                  "actors": {"Dog": {"radius": .7, "heights": [.75], "mask": 587}},      # layers 1, 2, 4, 7, 10
                  "area_layers": {bush: 1, light: 1, music: 1 << 2}}                    # music on layer 3: not the dog's
        cells = [cell(0.0, 0.0, areas=[bush]),            # matches
                 cell(1.0, 0.0, areas=[bush]),            # Isaac lost this bush's trigger
                 cell(2.0, 0.0, areas=[light]),           # the music zone there is masked out on both sides
                 cell(3.0, 0.0)]                          # Isaac has an extra light zone the release does not
        touched = {0.0: {bush}, 1.0: set(), 2.0: {light, music}, 3.0: {light}}

        def areas(spheres):
            self.assertEqual(spheres.shape, (4, 4))
            return [touched[x] for x in spheres[:, 0]]
        result = compare(header, cells, lambda r, c: [], lambda p: False, areas=areas)
        dog = result["actors"]["Dog"]
        self.assertEqual((dog["area_checked"], dog["area_agreement"], dog["area_cut_short"]), (4, 0.5, 0))
        wrong = sorted((m["x"], m["isaac_areas"]) for m in result["mismatches"] if m["kind"] == "different_areas")
        self.assertEqual(wrong, [(1.0, []), (3.0, [light])])

    def test_a_list_the_release_may_have_cut_short_only_needs_its_entries_on_the_isaac_side(self):
        four = [f"/root/Game/World/Area{i}" for i in range(4)]
        extra = "/root/Game/World/Area9"
        cells = [cell(0.0, 0.0, areas=four)]
        legacy = compare(HEADER, cells, lambda r, c: [], lambda p: False, areas=lambda s: [set(four) | {extra}])
        self.assertEqual((legacy["actors"]["Dog"]["area_agreement"], legacy["actors"]["Dog"]["area_cut_short"]), (1.0, 1))
        header = {**HEADER, "max_hits": 32}
        exact = compare(header, cells, lambda r, c: [], lambda p: False, areas=lambda s: [set(four) | {extra}])
        self.assertEqual(exact["actors"]["Dog"]["area_agreement"], 0.0)               # 4 of 32: nothing was cut
        flagged = [{**cells[0], "Dog": {**cells[0]["Dog"], "capped_areas": True}}]
        capped = compare(header, flagged, lambda r, c: [], lambda p: False, areas=lambda s: [set(four) | {extra}])
        self.assertEqual(capped["actors"]["Dog"]["area_agreement"], 1.0)
        missing = compare(header, flagged, lambda r, c: [], lambda p: False, areas=lambda s: [set(four[:3])])
        self.assertEqual(missing["actors"]["Dog"]["area_agreement"], 0.0)              # a release entry is missing

    def test_agreement_without_layers_scores_what_physx_actually_stops(self):
        header = {"cell_m": .5, "lift_m": .1, "actors": {"Dog": {"radius": .7, "heights": [.75], "mask": 587}}}
        bush = "/World/Environment/LI_bush_1/COL"
        cells = [{"x": 0.0, "z": 0.0, "Dog": {"origin_y": 0., "solid": [], "areas": []}}]
        result = compare(header, cells, lambda r, c: [bush], lambda p: False, {bush: 1 << 5}.get)["actors"]["Dog"]
        self.assertEqual((result["agreement"], result["agreement_without_layers"]), (1.0, 0.0))   # PhysX stops it


class OneSidedMeshTest(unittest.TestCase):
    """Godot's concave shapes stop a body from their front side only; PhysX's overlaps are two-sided."""

    def setUp(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics
        self.stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageUpAxis(self.stage, UsdGeom.Tokens.z)

        def wall(path, approximation="none", left_handed=False):
            # A 4 m x 2 m wall in the plane y = 5, wound so that USD's right-handed front faces -y.
            mesh = UsdGeom.Mesh.Define(self.stage, path)
            mesh.CreatePointsAttr([Gf.Vec3f(0, 5, 0), Gf.Vec3f(4, 5, 0), Gf.Vec3f(4, 5, 2), Gf.Vec3f(0, 5, 2)])
            mesh.CreateFaceVertexCountsAttr([4])
            mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 3])
            if left_handed:
                mesh.CreateOrientationAttr(UsdGeom.Tokens.leftHanded)
            UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr(approximation)
            return path
        self.wall = wall("/World/Wall")
        self.flipped = wall("/World/Flipped", left_handed=True)
        self.hull = wall("/World/Hull", approximation="convexHull")
        self.meshes = OneSidedMeshes(self.stage)

    def test_distances_to_a_triangle_inside_past_an_edge_and_past_a_corner(self):
        triangle = np.array([[[0.0, 0, 0], [2, 0, 0], [0, 2, 0]]])
        for point, expected in (([0.5, 0.5, 0.3], 0.3), ([1.0, -0.4, 0.0], 0.4), ([-0.3, -0.4, 0.0], 0.5)):
            self.assertAlmostEqual(float(triangle_distances(np.array(point), triangle)[0]), expected)

    def test_a_sphere_touches_from_the_front_only(self):
        self.assertTrue(self.meshes.touches(self.wall, (2.0, 4.7, 1.0), 0.35))      # in front (-y side), 0.3 m away
        self.assertFalse(self.meshes.touches(self.wall, (2.0, 5.3, 1.0), 0.35))     # behind it: Godot lets it be
        self.assertFalse(self.meshes.touches(self.flipped, (2.0, 4.7, 1.0), 0.35))  # leftHanded turns the front
        self.assertTrue(self.meshes.touches(self.flipped, (2.0, 5.3, 1.0), 0.35))

    def test_convex_and_other_colliders_are_not_one_sided_and_a_far_hit_is_left_to_physx(self):
        self.assertIsNone(self.meshes.touches(self.hull, (2.0, 5.3, 1.0), 0.35))
        self.assertIsNone(self.meshes.touches("/World/Missing", (0.0, 0.0, 0.0), 0.35))
        self.assertTrue(self.meshes.touches(self.wall, (2.0, 4.0, 1.0), 0.35))      # no face within reach: PhysX's call


if __name__ == "__main__":
    unittest.main()
