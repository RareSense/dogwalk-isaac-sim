"""Reconcile the released resource and feature census with the packaged runtime."""
import argparse
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock",type=Path)
    parser.add_argument("build",type=Path)
    args=parser.parse_args()
    def load(folder):
        walk=json.loads((folder/"walking.json").read_text())
        assert walk["success"] and walk["checkpoints"]==0
        return json.loads((folder/"features.json").read_text())
    before,after=load(args.stock),load(args.build/"features")
    declared=after["declared"]
    assert before["declared"]==declared and set(before["players"])==set(after["players"])
    assignments={"audio_files":["SOUND-01","SOUND-02","SOUND-03","SOUND-04"],"randomizers":["SOUND-01","SOUND-02"],
                 "prompt_resources":["LOOK-05"],"input_bindings":["UI-02","UI-03","UI-04"],"settings":["UI-06","SAVE-04"],
                 "dog_interactions":["DOG-03","DOG-04","PAIR-04"],"pinda_interactions":["PAIR-04","STORY-04","STORY-08"],
                 "dog_states":["DOG-01","DOG-02","DOG-03","DOG-04"],"pinda_states":["PAIR-01","PAIR-02","PAIR-03","PAIR-09"],
                 "emote_states":["LOOK-05","PAIR-02","PAIR-09"]}
    assert assignments.keys()==declared.keys()
    playing={label:sorted(k for k,v in r["players"].items() if v["first_playing_tick"] is not None) for label,r in (("original",before),("windows",after))}
    report={"candidate":json.loads((args.build/"candidate.json").read_text())["build_id"],"declared_identical":True,
            "counts":{**{k:len(v) for k,v in declared.items()},"settings":sum(map(len,declared["settings"].values())),
                      "randomizer_entries":sum(len(b["streams"]) for b in declared["randomizers"].values()),"unique_assigned_sound_and_bus_pairs":len(after["players"])},
            "acceptance_checks":assignments,"declarations":declared,"sound_players":after["players"],"observed_playing":playing,
            "emotes_seen":{"original":before["observed_emotes"],"windows":after["observed_emotes"]},
            "ordinary_story_interactions":{"original":before["observed_interactions"],"windows":after["observed_interactions"]},
            "scope":"Directly enumerated resources, game-defined inputs, UI settings, and character and emote enums in both running exports. Six-tick samples identify which sounds and prompts actually appeared on the unassisted alternate story route. Declared entries without sightings still need a reachability disposition. UI defaults and debugging inputs can exist without a player-facing interaction."}
    (args.build/"feature-inventory.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report["counts"])


if __name__=="__main__":main()
