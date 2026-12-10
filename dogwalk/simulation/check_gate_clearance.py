"""Compare bidirectional clearance in the two game gate states against live PhysX.

Each probe is a 1.4 m segment cast from both sides. The release's open gate leaf is a one-sided Godot
trimesh (its import script calls create_trimesh_collision; backface_collision is off), so a probe that
starts inside the leaf's mesh volume reports nothing in the release, while PhysX reports the face it
exits through. When that exit face lies exactly where the release's reverse probe on the same segment
enters (within EXIT_FACE_TOLERANCE_M), both engines found the same surface: the probe is counted as
agreeing and reported under 'exit_face_agreements'. The native scene deliberately keeps the leaf solid
from both sides (a real gate is), and the characters are still moved by the release's own physics.
"""
import argparse
import gzip
import json
from pathlib import Path
import sys
import traceback

PROBE_LENGTH_M = 1.4
EXIT_FACE_TOLERANCE_M = 0.002


def reverse_partners(rows):
    """Index of the probe covering the same segment in the opposite direction, for every probe."""
    def key(point, direction):
        return tuple(round(v, 3) for v in (*point, *direction))
    by_start = {key(r['from'], r['dir']): i for i, r in enumerate(rows)}
    partners = {}
    for i, r in enumerate(rows):
        end = [p + PROBE_LENGTH_M * d for p, d in zip(r['from'], r['dir'])]
        j = by_start.get(key(end, [-d for d in r['dir']]))
        if j is not None:
            partners[i] = j
    return partners


def same_surface_from_inside(row, partner, native_distance, native_shape):
    """True when the release missed only because the probe starts inside its one-sided mesh: the
    native hit is the face where the release's reverse probe enters the same shape."""
    if row['shape'] or partner is None or not partner['shape'] or native_distance is None:
        return False
    if partner['shape'].split('-')[-1] != native_shape:
        return False
    return abs(native_distance - (PROBE_LENGTH_M - partner['distance'])) <= EXIT_FACE_TOLERANCE_M


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'trace', 'reference', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    root = args.build.resolve()
    samples = json.loads(args.reference.read_text())
    sys.path.insert(0, str(root))
    sys.argv = sys.argv[:1]
    from isaacsim import SimulationApp
    app = SimulationApp({'headless': True, 'multi_gpu': False, 'create_new_stage': False,
                         'extra_args': ['--/app/settings/persistent=false']})
    code = 2
    try:
        import numpy as np
        import omni.timeline
        import omni.usd
        from omni.physx import get_physx_scene_query_interface
        from isaac_objects import Z_UP
        from simulation.native_gameplay import NativeGameplay
        scene = root / 'DOGWALK-Simulation'
        ctx = omni.usd.get_context()
        ctx.disable_save_to_recent_files()
        assert ctx.open_stage(str(scene / 'pond-preview/DOGWALK-World.usda'))
        stage = ctx.get_stage()
        stage.SetEditTarget(stage.GetSessionLayer())
        query = get_physx_scene_query_interface()
        timeline = omni.timeline.get_timeline_interface()
        readings = {}
        world = None
        with gzip.open(args.trace, 'rt', encoding='utf-8') as stream:
            for line in stream:
                frame = json.loads(line)
                if world is None:
                    world = NativeGameplay(stage, scene, root / 'data', frame)
                    timeline.play()
                    timeline.commit()
                else:
                    world.update(frame)
                enabled = frame['world']['gate'][:2]
                assert sum(enabled) == 1
                state = 'closed' if enabled[0] else 'open'
                if state in readings or frame['world']['phase'] != 'GAMEPLAY':
                    continue
                for _ in range(12):
                    app.update()
                colliders = {str(attr.GetPrim().GetPath()): key for key, attr in world.props.gate_colliders.items()}
                partners = reverse_partners(samples[state])
                tested = []
                for index, row in enumerate(samples[state]):
                    hits = []
                    def collect(hit):
                        key = colliders.get(str(hit.collision))
                        if key:
                            hits.append((float(hit.distance), key))
                        return True
                    query.raycast_all(tuple(Z_UP @ np.asarray(row['from'])), tuple(Z_UP @ np.asarray(row['dir'])),
                                      PROBE_LENGTH_M, collect, True)
                    native = min(hits) if hits else (None, '')
                    ref = row['shape']
                    if ref and ref not in ('COL-collision_primitive-CLOSED', 'COL-collision_primitive-OPEN'):
                        tested.append({'excluded': 'A different shape in the released gate occluded its moving leaf', 'shape': ref})
                        continue
                    expected = ref.split('-')[-1] if ref else ''
                    delta = None if not (expected and native[1]) else abs(native[0]-row['distance'])
                    partner = samples[state][partners[index]] if index in partners else None
                    exit_face = same_surface_from_inside(row, partner, native[0], native[1])
                    tested.append({'expected': expected, 'observed': native[1], 'depth_error_m': delta,
                                   'source_distance': row['distance'], 'native_distance': native[0],
                                   'exit_face_of_release_mesh': exit_face,
                                   'agrees': expected == native[1] or exit_face})
                readings[state] = tested
                if len(readings) == 2:
                    break
        assert set(readings) == {'closed', 'open'}
        summary = {}
        for state, rows in readings.items():
            cases = [r for r in rows if 'expected' in r]
            depths = [r['depth_error_m'] for r in cases if r['depth_error_m'] is not None]
            summary[state] = {'rays': len(rows), 'comparable': len(cases), 'excluded': len(rows)-len(cases),
                              'reference_blocked': sum(bool(r['expected']) for r in cases),
                              'reference_clear': sum(not r['expected'] for r in cases),
                              'mismatches': sum(not r['agrees'] for r in cases),
                              'exit_face_agreements': sum(r['exit_face_of_release_mesh'] for r in cases),
                              'max_hit_distance_error_m': max(depths, default=None)}
        report = {'candidate': json.loads((root/'candidate.json').read_text())['build_id'], 'summary': summary,
                  'grid': 'Five heights from 12 cm to 1.15 m above gate base, 13 lateral positions and two directions. Only the moving gate leaves are compared.',
                  'samples': readings}
        args.output.write_text(json.dumps(report, indent=2)+'\n')
        print(summary, flush=True)
        code = 0
    except Exception:
        traceback.print_exc()
    finally:
        app.close(exit_code=code)


if __name__ == '__main__':
    main()
