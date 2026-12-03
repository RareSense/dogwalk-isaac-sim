"""Measure playable streams, sound levels and presented game phases in a native capture."""
import argparse
import bisect
import csv
import json
from pathlib import Path
import shutil
import subprocess
import wave

import numpy as np

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args=parser.parse_args()
    run=args.run.resolve()
    recording=json.loads((run/"recording.json").read_text())
    media=run/"native-gameplay.mp4"
    tools=shutil.which("ffprobe")
    probe=json.loads(subprocess.check_output([tools,"-v","error","-show_entries","stream=index,codec_type,codec_name,duration,start_time,width,height,channels,sample_rate,nb_frames","-of","json",str(media)]))
    video=next(s for s in probe["streams"] if s["codec_type"]=="video")
    audio=next(s for s in probe["streams"] if s["codec_type"]=="audio")
    def db(value):return float(20*np.log10(max(float(value),1e-10)))
    rms=[];maxabs=0.;clipped=0;total=0
    with wave.open(str(run/"source-mix.wav")) as wav:
        assert wav.getsampwidth()==2
        rate=wav.getframerate()
        while block:=wav.readframes(rate):
            samples=np.frombuffer(block,dtype="<i2").astype(np.float64)/32768.
            rms.append(db(np.sqrt(np.square(samples).mean())))
            maximum=np.abs(samples)
            maxabs=max(maxabs,float(maximum.max()))
            clipped+=int((maximum>=32767/32768.).sum())
            total+=samples.size
    with (run/"presentation.csv").open() as f:
        clocks=[(int(r["source_tick"]),float(r["wall_seconds"])) for r in csv.DictReader(f)]
    ticks=[r[0] for r in clocks]
    phases={}
    with (run/"native.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            r=json.loads(line)
            wall=clocks[min(bisect.bisect_left(ticks,r["game_tick"]),len(clocks)-1)][1]
            phases.setdefault(r["phase"],[]).append(rms[min(int(wall),len(rms)-1)] if rms else -200.)
    output={"candidate":json.loads((run/"native-result.json").read_text())["build"],"mixer":recording["mixer"],
            "streams":probe["streams"],"audio_video_duration_difference_s":abs(float(video["duration"])-float(audio["duration"])),
            "game_mixer_peak_dbfs":db(maxabs),"clipped_sample_fraction":clipped/max(total,1),
            "seconds_with_rms_above_minus_60_dbfs":sum(r>-60 for r in rms),"mix_duration_seconds_rounded_up":len(rms),
            "median_dbfs_in_sampled_seconds_by_phase":{k:float(np.median(v)) for k,v in phases.items()},
            "wall_sampling_fps":(len(clocks)-1)/(clocks[-1][1]-clocks[0][1]),
            "source_clock_span_s":(ticks[-1]-ticks[0])/60,
            "check_scope":"Stored original game mix and encoded presentation. Physical speaker output, event perceptual alignment and listening quality require separate checks."}
    (run/"media.json").write_text(json.dumps(output,indent=2))
    print(json.dumps(output),flush=True)
    if not recording["muxed"] or len(rms)==0 or maxabs<.001 or output['audio_video_duration_difference_s']>3:raise SystemExit(2)
if __name__=="__main__":main()
