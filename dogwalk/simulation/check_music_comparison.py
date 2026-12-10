"""Compare the actual fourteen-layer mixer along complete, ordinary-input routes."""
import argparse
import json
from itertools import groupby
from pathlib import Path

import numpy as np


def observe(folder):
    rows = [json.loads(line) for line in (folder / "music.jsonl").read_text().splitlines()]
    walk = json.loads((folder / "walking.json").read_text())
    assert walk["success"] and walk["checkpoints"] == 0
    assert len(rows[0]["streams"]) == 14 and all(len(r["levels_db"]) == 14 for r in rows)
    return rows


def transitions(rows, key):
    return [(next(group)["tick"],value) for value,group in groupby(rows,lambda r:r[key])]


def zone_comparison(stock, native):
    left = [list(group) for _,group in groupby(stock,lambda r:r["zone"])]
    right = [list(group) for _,group in groupby(native,lambda r:r["zone"])]
    assert [g[0]["zone"] for g in left] == [g[0]["zone"] for g in right]
    visits=[]
    for ref,other in zip(left,right):
        ref_time = np.array([r["tick"]-ref[0]["tick"] for r in ref])
        other_time = np.array([r["tick"]-other[0]["tick"] for r in other])
        times=ref_time[ref_time<=other_time[-1]]
        targets=np.asarray([r["levels_db"][10:] for r in other]).T
        native_db=np.column_stack([np.interp(times,other_time,layer) for layer in targets])
        original_db=np.asarray([r["levels_db"][10:] for r in ref])[:len(times)]
        errors=np.abs(original_db-native_db)
        visits.append({"area":ref[0]["zone"],"original_tick":ref[0]["tick"],"windows_tick":other[0]["tick"],
                       "matching_period_samples":len(times),"four_location_layers_db_error_median":round(float(np.median(errors)),4),
                       "four_location_layers_db_error_p95":round(float(np.percentile(errors,95)),4),
                       "four_location_layers_db_error_peak":round(float(errors.max()),4)})
    return visits


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references",type=Path,nargs="+")
    parser.add_argument("build",type=Path)
    args=parser.parse_args()
    originals=[observe(p) for p in args.references]
    windows=observe(args.build/"music-route")
    assert all(r[0]["streams"]==windows[0]["streams"] for r in originals)
    comparisons=[zone_comparison(stock,windows) for stock in originals]
    runs={key:{"samples":len(rows),"music_clip_requests":transitions(rows,"target_clip"),
               "movement_states":transitions(rows,"movement"),"phases":transitions(rows,"phase"),
               "music_bus":sorted({r["bus"] for r in rows})} for key,rows in
          [*(("original-"+str(i+1),rows) for i,rows in enumerate(originals)),("windows",windows)]}
    report={"candidate":json.loads((args.build/"candidate.json").read_text())["build_id"],"layers":windows[0]["streams"],
            "runs":runs,"zones_in_order":[r["area"] for r in comparisons[0]],"comparisons":comparisons,
            "method":"The actual source and Windows game mixers emitted layer gain and active states every six game ticks and on state changes. Area layers were compared by elapsed game ticks since the same zone entry. The separate full native recording contains the final stereo mix. These gain traces do not establish stereo waveform alignment or which random one-shot sound played."}
    (args.build/"music-comparison.json").write_text(json.dumps(report,indent=2)+"\n")
    print({k:r["samples"] for k,r in runs.items()},len(comparisons[0]),'area entries')


if __name__=="__main__":main()
