"""Compare the default installed player with matched moving controls along the pond."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from check_pond_isolation_results import clip_image, reference_sequence


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('controls',type=Path);ap.add_argument('candidate',type=Path)
    a=ap.parse_args();current=a.candidate;study=a.controls
    files={'older_mark':study/'comparison.mp4','no_mark':study/'pond-no-streak.mp4','installed':current/'comparison.mp4'}
    reference={k:reference_sequence(p) for k,p in files.items()}
    results=[];illustrations={}
    for tick in (4149,4155,4161,4164,4167,4173,4179):
        base_index=(tick-3960)//3
        template=reference['older_mark'][base_index]
        chosen={};alignment={};patches={}
        for key,sequence in reference.items():
            distances=np.abs(sequence-template).mean(axis=(1,2,3))
            index=int(np.argmin(distances));chosen[key]=3960+3*index;alignment[key]=float(distances[index])
            frame=clip_image(files[key],chosen[key]);y,x=np.indices(frame.shape[:2]);red=frame.astype(int)
            face=((red[:,:,0]>155)&(red[:,:,0]>red[:,:,1]+80)&(red[:,:,0]>red[:,:,2]+65)&(y>285)&(x>80)&(x<850))
            ys,xs=np.nonzero(face)
            if not len(xs):raise ValueError('Pinda could not be located in '+key)
            # Red coat centres align the patch in the final few pixels after the
            # full original images have selected the corresponding game moment.
            cx,cy=int(np.median(xs)),int(np.median(ys))
            patches[key]=frame[cy-9:cy+28,cx-92:cx-35].astype(float)
            if tick==4164:
                illustrations[key]=Image.fromarray(frame).crop((cx-145,cy-78,cx+74,cy+67))
                if key=='installed':
                    orig=clip_image(files[key],chosen[key],True)
                    illustrations['original']=Image.fromarray(orig).crop((cx-145,cy-78,cx+74,cy+67))
        before=float(np.abs(patches['older_mark']-patches['no_mark']).mean())
        after=float(np.abs(patches['installed']-patches['no_mark']).mean())
        results.append({'reference_tick':tick,'source_ticks':chosen,'alignment_mae_reference_only':alignment,
                        'old_patch_error_to_hidden_control':before,'fixed_patch_error_to_hidden_control':after})
    ordered=[('Released DOGWALK','original'),('Earlier Isaac build','older_mark'),('Trail hidden for control','no_mark'),('Installed correction','installed')]
    board=Image.new('RGB',(2*330,2*249+38),'#172028');draw=ImageDraw.Draw(board);font=ImageFont.load_default(size=16)
    draw.text((8,8),'DOGWALK  /  Normal play through the frozen pond',fill='white',font=font)
    for i,(label,key) in enumerate(ordered):
        x=i%2*330;y=38+(i//2)*249
        draw.text((x+6,y+2),label,fill='white',font=font)
        board.paste(illustrations[key].resize((326,216),Image.Resampling.LANCZOS),(x+2,y+27))
    board.save(current/'pond-live-comparison.jpg',quality=96)
    wins=sum(r['fixed_patch_error_to_hidden_control']<r['old_patch_error_to_hidden_control'] for r in results)
    common_tick=json.loads((current/'comparison.json').read_text())['ticks']
    assert len(common_tick)==160 and all(b-a==3 for a,b in zip(common_tick,common_tick[1:]))
    out={'candidate':json.loads((current/'candidate.json').read_text())['build_id'],
         'prior_with_artifact':json.loads((study/'candidate.json').read_text())['build_id'],
         'ordinary_play_control_passed':wins==len(results),'closer_to_hidden_control':wins,'comparisons':results,
         'median_patch_error_before':float(np.median([r['old_patch_error_to_hidden_control'] for r in results])),
         'median_patch_error_after':float(np.median([r['fixed_patch_error_to_hidden_control'] for r in results])),
         'frames_in_unmodified_installed_player_clip':len(common_tick),
         'method':'Select times using only the original-render halves, then align the patch behind the red coat separately in each native frame. Each patch is 57 by 37 pixels. The hidden-mark passage is a visual control for an earlier oversized drawing. Its RGB difference does not measure the physical realism or absolute color of the ice. The default same-build trail is separately observed with a close-up and mounted rover sensor.'}
    (current/'pond-live-comparison.json').write_text(json.dumps(out,indent=2)+'\n')
    print(wins,len(results),out['median_patch_error_before'],out['median_patch_error_after'])


if __name__=='__main__':main()
