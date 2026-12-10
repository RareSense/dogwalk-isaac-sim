"""Measure the two characters' independent bind poses, animations, cues and sounds."""
import argparse
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import sys

import numpy as np
from pxr import Usd,UsdGeom

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from isaac_objects import Z_UP
from simulation.native_gameplay import NativeGameplay


def records(path):
    with path.open() as stream:
        for line in stream:yield json.loads(line)


def matrix(values):
    a=np.eye(4)
    a[:3]=np.asarray(values).reshape(3,4)
    return a


def apply(matrix_,points):
    return points@matrix_[:3,:3].T+matrix_[:3,3]


def expected_vertices(spec,surface,state,skeleton):
    points=np.array(surface['points'],dtype=float)
    if 'attachment' in spec:
        points=apply(matrix(state['transform']),points)
    else:
        for strength,delta in zip(state['blends'],surface['morphs']):
            if strength and delta:
                shift=np.asarray(delta);points[shift[:,0].astype(int)]+=strength*shift[:,1:]
        joints=np.asarray(surface['joints']).reshape(len(points),-1)
        weights=np.asarray(surface['weights']).reshape(joints.shape)
        posed=np.zeros_like(points)
        for bind,bone in enumerate(spec['indices']):
            influence=(weights*(joints==bind)).sum(axis=1)
            selected=influence>0
            if not selected.any():continue
            local=apply(matrix(spec['inverse_bind'][bind]),points[selected])
            posed[selected]+=influence[selected,None]*apply(matrix(skeleton['bones'][bone]),local)
        points=posed
    return apply(matrix(skeleton['m']),points)@Z_UP.T


def compare_geometry(poses,parts):
    scene=ROOT/'build/native-scene';assets=ROOT/'build/native-gameplay-resources'
    stage=Usd.Stage.Open(str(scene/'pond-preview/DOGWALK-World.usda'))
    game=None;previous={};largest=0.;vertices=0;shown=Counter(); frames=0; flagged=[]
    states={'Dog':Counter(),'Child':Counter()}
    for row in records(poses):
        frame=row.get('frame',row)
        if game is None:game=NativeGameplay(stage,scene,assets,frame)
        else:game.update(frame)
        frames+=1
        packet=frame['characters'];previous.update(packet['meshes']);cache=UsdGeom.XformCache()
        for actor in states:states[actor][frame['actors'][actor]['state']]+=1
        for name,spec in parts.items():
            actor,piece=name.split('/');state=previous[name]
            for i,surface in enumerate(spec['surfaces']):
                mesh=UsdGeom.Mesh.Get(stage,f'/World/Characters/{actor}/PaperModel/{piece}/Surface_{i}')
                visible=mesh.ComputeVisibility()!=UsdGeom.Tokens.invisible
                assert visible==state['visible'],(frame['tick'],name)
                if not visible:continue
                shown[name]+=1
                expected=expected_vertices(spec,surface,state,packet['skeletons'][actor])
                transform=np.asarray(cache.GetLocalToWorldTransform(mesh.GetPrim())).T
                observed=apply(transform,np.asarray(mesh.GetPointsAttr().Get()))
                error=float(np.linalg.norm(expected-observed,axis=1).max())
                if error>.0002:flagged.append([int(frame['tick']),name,error])
                largest=max(largest,error);vertices+=len(expected)
    return {'pose_samples':frames,'surfaces_visible_by_piece':dict(shown),'world_vertex_comparisons':vertices,
            'largest_error_m':largest,'above_0_2_mm':flagged,'model_pieces_checked':len(parts),
            'animations':{actor:dict(counts) for actor,counts in states.items()}}


def summarize(folder):
    walk=json.loads((folder/'walking.json').read_text());rows=list(records(folder/'affection.jsonl'))
    assert walk['success'] and walk['checkpoints']==0
    active=[r for r in rows if r['dog_action'] and r['child_action']]
    return {'phases':[s for s,_ in groupby(rows,lambda r:r['phase'])],
            'mutual_actions':[list(s) for s,_ in groupby(active,lambda r:(r['dog_action'],r['child_action']))],
            'recognized_animations':sorted({(r['child_animation'],r['dog_animation']) for r in active}),
            'active_ticks':len(active),'music_movement_ids':sorted({r['music'] for r in rows}),
            'sound_players':sorted({tuple(s) for r in active for s in r['sounds']}),
            'emotes':sorted({r['cue'] for r in rows}),'mood_range':[min(r['mood'] for r in rows),max(r['mood'] for r in rows)],
            'fixture_tick':rows[-1]['fixture_tick'],'last_child_state':rows[-1]['child_state'],'last_dog_state':rows[-1]['dog_state']}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('stock',type=Path);ap.add_argument('build',type=Path)
    a=ap.parse_args();parts=json.loads((ROOT/'build/native-gameplay-resources/DOGWALK-characters.json').read_text())['parts']
    report={}
    for name in ('natural','snuggle','superlick','breakdown'):
        folder=a.build/('affection-'+name); original=summarize(a.stock/name);windows=summarize(folder)
        assert original['phases']==windows['phases'] and original['mutual_actions']==windows['mutual_actions']
        geometry=compare_geometry(folder/'affection-poses.jsonl',parts)
        report[name]={'released':original,'windows':windows,'native_world':geometry}
        print(name,windows['mutual_actions'],geometry['world_vertex_comparisons'],geometry['largest_error_m'],flush=True)
    output={'candidate':json.loads((a.build/'candidate.json').read_text())['build_id'],'cases':report,
            'method':'Each gesture used the normal action button. The natural case follows an ordinary opening, lick and 21 seconds of petting before walking away. Snuggle starts with mood 4, superlick starts with stamina 0, and breakdown starts with mood 1 and stamina 0. No actor or animation was repositioned. Geometry compares all visible model vertices against the original skin, skeleton, blend shapes and attachment transforms. A bone being in the correct place does not by itself establish visibility in the final image.'}
    (a.build/'affection-comparison.json').write_text(json.dumps(output,indent=2)+'\n')


if __name__=='__main__':main()
