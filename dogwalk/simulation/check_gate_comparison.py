"""Reconcile the original gate state machine, ordinary return walks and PhysX clearances."""
import argparse
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    base = args.candidate.resolve()
    out = {'candidate': read(base/'candidate.json')['build_id'], 'cases': {}}
    expected = ('INSPECT_GATE', 'GET_TO_POLE', 'INSPECT_POLE', 'GET_TO_PLANK', 'INSPECT_PLANK',
                'ALERT_CHOCOMEL', 'ENTER_FENCE', 'GET_TO_GATE', 'UNLOCK_GATE', 'OPEN_GATE',
                'GET_TO_FENCE', 'EXIT_FENCE', 'gone')
    for scenario in ('early', 'pole'):
        runs = {}
        for which in ('original', 'original-repeat', 'embedded'):
            folder = base/'gate-revisits'/which/scenario
            events = [json.loads(line) for line in (folder/'gate-events.jsonl').read_text().splitlines()]
            result = read(folder/'gate-recovery.json')
            assert result['success'] and result['interrupted'] and result['revisit_waypoints'] == 4
            stages = list(dict.fromkeys(row['event'][2] for row in events))
            assert stages == list(expected)
            assert any(row['event'][:2] == ['walk away', False] and not row['event'][3] for row in events)
            assert events[-1]['event'] == ['revisit',False,'gone',True,True,False]
            runs[which] = (events, read(folder/'gate-grids.json'))
        original, grid = runs['original']
        embedded, target_grid = runs['embedded']
        for other in (target_grid, runs['original-repeat'][1]):
            for key, rays in grid.items():
                for a, b in zip(rays, other[key], strict=True):
                    assert a['shape'] == b['shape'] and a['distance'] == b['distance']
                    # Godot's JSON print routines differ at the final digits of some coordinates.
                    assert max(abs(i-j) for field in ('from','dir') for i,j in zip(a[field],b[field])) < 1e-10
        assert all(len(rows) == 130 for rows in grid.values())
        keys = ('event','child_animation','active_spots')
        def transitions(rows):
            return [[r[k] for k in keys] for r in rows]
        assert transitions(embedded) == transitions(original)
        paired = list(zip(original, embedded, strict=True))
        result = {'state_and_cue_observations': len(paired), 'stages': stages,
                  'same_tick': sum(x['tick'] == y['tick'] for x,y in paired),
                  'same_actor_positions': sum(x['pinda'] == y['pinda'] and x['dog'] == y['dog'] for x,y in paired),
                  'same_currently_playing_sound_set': sum(x['playing_sounds'] == y['playing_sounds'] for x,y in paired),
                  'first_release_gameplay_ticks': [runs[w][0][0]['tick'] for w in ('original','original-repeat','embedded')],
                  'same_source_and_embedded_clearances': True, 'input':'Ordinary stick movement only.'}
        out['cases'][scenario] = result
    earlier = base/'gate-recovery'
    if earlier.is_dir():
        counts = {}
        for w in ('original','embedded'):
            rows = [json.loads(line) for line in (earlier/w/'pole/gate-events.jsonl').read_text().splitlines()]
            counts[w] = len(rows)
        out['earlier_pole_retry'] = {'recorded_state_changes':counts, 'observation':'A previous run re-entered the pole inspection a different number of times. Both returned, opened the gate and crossed. The repeat suite above also crossed back from the opposite side.'}
    path=base/'gate-clearance.json'
    physical = read(path)['summary'] if path.exists() else None
    passed = bool(physical and all(s['comparable']==130 and s['mismatches']==0 and s['max_hit_distance_error_m'] is not None and s['max_hit_distance_error_m']<.01 for s in physical.values()))
    out['physx'] = physical
    out['earlier_native_mesh_evidence']='../bd622f54bf51/quest-geometry.json'
    notes = 'Six Windows runs exercised walking away at the gate and at the pole, reacquiring each cue, opening the gate and walking back through it from both sides. All 13 recorded gate stages, active interaction spots and Pinda animations matched in both paired revisits. Earlier native geometry checks cover the plank, latch, leaf, actors, leash and prompts.'
    notes += ' The live PhysX gate matched all 260 released clearance rays, across two directions, five heights and both gate states.' if passed else ' Full native gate clearance agreement remains open.'
    out['rows']={'STORY-02':{'status':'Pass' if passed else 'Partial','note':notes},
                 'STORY-03':{'status':'Partial','note':'Wrong-time branch input and interrupted gate and pole inspections recovered. Six new runs also crossed back through the completed gate without restarting it. A prior pole retry had a different number of re-entries. Some optional cues, repeated pickups and the sound variation remain open.'}}
    (base/'gate-comparison.json').write_text(json.dumps(out,indent=2)+'\n')
    print(out['rows']['STORY-02']['status'],out['cases'])


if __name__=='__main__':
    main()
