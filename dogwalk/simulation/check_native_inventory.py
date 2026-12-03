"""Resolve the packaged DOGWALK placement register against its USD stage and stock-game census."""
import argparse
from collections import Counter
import csv
import gzip
import json
from pathlib import Path

from pxr import Sdf, Usd


def records(path):
    with gzip.open(path,"rt",encoding="utf-8") as file:
        yield from csv.DictReader(file)


def check(folder,evidence):
    inventory=folder/"physics"
    receipt=json.loads((inventory/"coverage.json").read_text())
    scene=folder/"pond-preview/DOGWALK-World.usda"
    if not scene.is_file():scene=folder/"creek-preview/DOGWALK-Creek.usda"
    stage=Usd.Stage.Open(Sdf.Layer.FindOrOpen(str(scene)),Sdf.Layer.CreateAnonymous())
    stage.SetEditTarget(stage.GetSessionLayer())
    stage.GetPrimAtPath("/World/StoryProps").SetActive(True)
    with gzip.open(inventory/"runtime-nodes.jsonl.gz","rt") as file:
        visual_types={"MeshInstance3D","MultiMeshInstance3D","GPUParticles3D","GPUParticlesCollisionBox3D"}
        census={record["path"]:record["type"] for line in file if (record:=json.loads(line))["type"] in visual_types}
    paths=set()
    roles=Counter()
    refs=set()
    for row in records(inventory/"objects.csv.gz"):
        assert row["released_path"] not in paths
        paths.add(row["released_path"])
        assert row["match"] and row["physical_assignment"]
        roles[row["physical_assignment"]]+=1
        refs.update(json.loads(row["usd_visual_parts"]))
        refs.update(json.loads(row["usd_contact_shapes_or_groups"]))
    assert paths==set(census),(len(paths-set(census)),len(set(census)-paths))
    missing=[path for path in refs if not stage.GetPrimAtPath(path)]
    assert not missing,missing[:8]
    places=list(records(inventory/"source-placements.csv.gz"))
    assert len(places)==receipt["source_world_placements_including_nested_collections"]
    archived=receipt["build_details"]["source_only_placements_disabled"]
    for name in receipt["source_only_meshes"]:
        assert any(name.startswith(base+"/") and not stage.GetPrimAtPath(base).IsActive() for base in archived),name
    for row in places:
        path=row["usd_placement"]
        assert stage.GetPrimAtPath(path) or any(path.startswith(base+"/") for base in archived),path
    assert not receipt["unmapped_original_shapes"] and not receipt["unresolved_contact_rows"]
    assert not receipt["objects_without_contact_assignment"]
    ending=json.loads((evidence/"usd-assisted-story.json").read_text())
    candidate=json.loads((evidence/"candidate.json").read_text())["build_id"]
    assert ending["candidate"]==candidate
    assert len(ending["visible_ending_mesh_groups"])==receipt["release_matches"]["released_ending_prop"]
    return {"candidate":candidate,"scene":str(scene.relative_to(folder)),"stock_mesh_paths":sum(t=="MeshInstance3D" for t in census.values()),
            "stock_procedural_effect_nodes":sum(t!="MeshInstance3D" for t in census.values()),"accounted_visual_paths":len(paths),
            "resolved_register_targets":len(refs),"source_placements":len(places),"source_only_meshes":len(receipt["source_only_meshes"]),
            "reconciled_source_only_roots":archived,"original_collision_shapes_in_register":receipt["all_original_collision_shapes"],
            "unresolved_registered_shapes":len(receipt["unmapped_original_shapes"]),"placement_roles":dict(roles),
            "ending_mesh_groups_seen_in_their_phase":len(ending["visible_ending_mesh_groups"])}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("evidence",type=Path)
    args=parser.parse_args()
    report=check(args.folder,args.evidence)
    (args.evidence/"inventory.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report["accounted_visual_paths"],"stock visual paths and",report["source_placements"],"placements")
