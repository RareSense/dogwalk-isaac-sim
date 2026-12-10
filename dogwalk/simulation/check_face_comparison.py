"""Pair released and RTX portraits with an independent native visibility measurement."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('original',type=Path);ap.add_argument('candidate',type=Path)
    a=ap.parse_args();folder=a.candidate/'face-views'
    hardware=json.loads((folder/'hardware.json').read_text());records=[]
    views=sorted(hardware['views'],key=lambda v:(v['case'],v['animation'],['front','side','back'].index(v['angle'])))
    if not views:raise ValueError('No matched portraits')
    examples=[]
    for v in views:
        source=a.original/v['case']/(v['animation']+'-'+v['angle']+'.png')
        before=Image.open(source).convert('RGB');after=Image.open(folder/v['file']).convert('RGB')
        assert before.size==after.size==(512,384)
        rgb=np.asarray(before).astype(float);native=np.asarray(after).astype(float)
        assert np.max(np.std(rgb,axis=(0,1)))>7. and np.max(np.std(native,axis=(0,1)))>7.
        parts=v['visible_paper_surfaces_and_pixels']
        characters={actor:sum(n for k,n in parts.items() if '/Characters/'+actor+'/' in k) for actor in ('Child','Dog')}
        faces={actor:{k.split('/PaperModel/')[1]:n for k,n in parts.items() if '/Characters/'+actor+'/' in k and
                     any(piece in k.split('/PaperModel/')[1].lower() for piece in ('nose','mouth','eye','ear','tongue'))} for actor in characters}
        records.append({'case':v['case'],'animation':v['animation'],'angle':v['angle'],'tick':v['tick'],'actor_pixels':characters,
                        'visible_eye_nose_mouth_ear_surfaces':faces,'whole_image_rgb_mae':round(float(np.abs(rgb-native).mean()),2)})
        if (v['case'],v['animation'],v['angle']) in [('natural','licking-pinda','side'),('natural','petting-loops','front'),
                                                     ('snuggle','snuggle','side'),('superlick','superlick','front')]:
            examples.append((v,before,after))
    board=Image.new('RGB',(740,48+len(examples)*240),'#172028');draw=ImageDraw.Draw(board);font=ImageFont.load_default(size=16)
    for x,label in [(8,'Released DOGWALK'),(378,'Isaac Sim')]: draw.text((x,8),label,font=font,fill='white')
    for i,(v,before,after) in enumerate(examples):
        y=40+i*240;draw.text((10,y),v['animation'].replace('-',' ').capitalize()+'  /  '+v['angle']+' camera',font=font,fill='white')
        for x,img in [(2,before),(372,after)]:
            img.thumbnail((364,212),Image.Resampling.LANCZOS);board.paste(img,(x+(364-img.width)//2,y+23))
    board.save(a.candidate/'face-comparison.jpg',quality=95)
    result={'candidate':hardware['candidate'],'paired_views':len(records),'comparisons':records,
            'method':'Each pair uses the same recorded actor pose, camera and image size. Native visibility comes from renderer instance IDs. The expected visible pieces vary by viewing direction and occlusion. Whole-image color error includes the snow and surroundings, and is not a character identity or fidelity score.'}
    (a.candidate/'face-comparison.json').write_text(json.dumps(result,indent=2)+'\n')
    print(len(views),'matched portraits;',sum(bool(r['actor_pixels']['Dog']) for r in records),'views with dog pixels')


if __name__=='__main__':main()
