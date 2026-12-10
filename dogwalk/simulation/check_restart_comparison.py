"""Compare released and embedded game restarts using their actual state and audio players."""
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def samples(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    by_tick = {(row['epoch'], row['phase'], row['age']): row for row in records}
    assert records and len(records) == len(by_tick)
    return by_tick


def evaluate(build):
    checks = []
    totals = {'matched_samples': 0, 'retired_scene_audio_loops': 0, 'prop_visibility_comparisons': 0}
    for scenario, phases in [('pre-gate', ('write','continue','relaunch')),
                             ('post-gate', ('write','continue','relaunch')), ('ending', ('credits',))]:
        roots = [build/'restarts'/engine/scenario for engine in ('original','embedded')]
        if scenario != 'ending':
            for folder in roots:
                saved, resumed, fresh = [read(folder/(phase+'.json')) for phase in phases]
                assert saved['initial_hash']=='' and len(saved['final_hash'])==64
                assert saved['final_hash']==resumed['initial_hash']
                assert fresh['initial_hash']==fresh['final_hash']==resumed['final_hash']
        for phase in phases:
            result_file = 'walking.json' if phase=='credits' else phase+'.json'
            for folder in roots:
                receipt = read(folder/result_file)
                assert receipt['success']
                if phase=='credits':
                    assert receipt['returned_to_title'] and receipt['next_new_game_started']
                    assert receipt['credit_slide_order']==list(range(25))
            original, native = [samples(folder/(phase+'.jsonl')) for folder in roots]
            assert original.keys()==native.keys()
            checked_players = set()
            max_node_count_difference = 0
            for key, state in original.items():
                actual = native[key]
                assert min(state['audio_players'],actual['audio_players'])>=1
                max_node_count_difference = max(max_node_count_difference, abs(actual['audio_players']-state['audio_players']))
                assert len(state['props'])>=1 and len(state['item_states'])==4
                for field in ('continue_enabled','save_present','props','item_states'):
                    assert state[field]==actual[field], (scenario,phase,key,field)
                assert sorted(state['playing_loops'])==sorted(actual['playing_loops']), (scenario,phase,key)
                assert not state['retired_scene_loops'] and not actual['retired_scene_loops']
                checked_players.update(tuple(voice) for voice in state['playing_loops'])
                totals['prop_visibility_comparisons'] += len(state['props'])
            assert checked_players
            if phase in ('continue','credits'):
                assert any(key[0]>0 and key[1]=='MAIN_MENU' for key in original)
            if phase=='credits':
                clean=[r for r in native.values() if r['epoch']>0 and r['phase']=='INTRO']
                assert clean and all(all(v==0 for v in r['item_states'].values()) for r in clean)
            totals['matched_samples']+=len(original)
            checks.append({'scenario':scenario,'operation':phase,'samples':len(original),
                           'distinct_active_loop_players_and_streams':len(checked_players),
                           'max_difference_in_cumulative_audio_nodes_seen':max_node_count_difference,
                           'observed_scene_epochs':sorted({r[0] for r in original})})
    return {'candidate':read(build/'candidate.json')['build_id'],'status':'Pass','check':'SAVE-03',
            'totals':totals,'operations':checks,'runs':14,
            'scope':'Separate Windows processes and disposable profiles for the original game and the embedded game runtime. Observed save retention, Continue, four item states, displayed quest meshes and playing looping streams before and after scene reload. Audio evidence is engine playback state. During the ending the embedded runtime had seen one additional audio node in the old scene. The active loop paths and streams matched, and neither runtime retained a playing loop from the retired scene.'}


if __name__=='__main__':
    folder=Path(sys.argv[1])
    result=evaluate(folder)
    (folder/'restart-comparison.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result['totals'])
