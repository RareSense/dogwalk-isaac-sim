"""Use original component visibility interventions to audit native dog portraits."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


GROUPS=('eyes','nose','mouth','ears','legs','collar','paper')


def rgb(path):
    return np.asarray(Image.open(path).convert('RGB'),dtype=np.int16)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('candidate',type=Path)
    args=parser.parse_args()
    folder=args.folder
    hardware=json.loads((folder/'hardware.json').read_text())
    rows=[]
    plates=[]
    for view in hardware['views']:
        case,name,angle=(view[k] for k in ('case','animation','angle'))
        stem=folder/case/(name+'-'+angle)
        photo=rgb(stem.with_suffix('.png'))
        repeat=rgb(stem.with_name(stem.name+'-repeat.png'))
        noise=np.abs(photo-repeat).max(axis=2)
        native=np.asarray(Image.open(stem.with_name(stem.name+'-parts.png')))
        paired=rgb(stem.with_name(stem.name+'-native.png'))
        assert native.shape==photo.shape[:2]==paired.shape[:2]
        result={'case':case,'action':name,'angle':angle,'tick':view['tick'],'groups':{},
                'release_repeat_p99_change':float(np.quantile(noise,.99))}
        for index,group in enumerate(GROUPS,1):
            hidden=rgb(stem.with_name(stem.name+'-hide-'+group+'.png'))
            # Real camera/color differences after hiding a part may include its shadow.
            # A repeated source frame estimates noise. A local projection overlap is
            # diagnostic, not a proof that every changing pixel belongs to the part.
            changed=np.minimum(np.abs(photo-hidden).max(axis=2),np.abs(repeat-hidden).max(axis=2)) > np.maximum(12,noise*2+4)
            target=native==index
            around=np.asarray(Image.fromarray(np.uint8(target)*255).filter(ImageFilter.MaxFilter(9)))>0
            count=int(changed.sum())
            overlap=int((changed & around).sum())
            result['groups'][group]={'released_changed_pixels':count,'isaac_visible_pixels':int(target.sum()),
                                     'released_change_within_four_pixels_of_native_part':overlap}
        rows.append(result)
        if angle=='side' or (angle=='front' and name in ('barking','receiving-treat')):
            plates.append((name,angle,photo,paired))
    missing=[{'action':row['action'],'angle':row['angle'],'group':grp,'source_change':values['released_changed_pixels']}
             for row in rows for grp,values in row['groups'].items()
             if values['released_changed_pixels']>=25 and not values['isaac_visible_pixels']]
    cases={row['action'] for row in rows}
    out={'candidate':hardware['candidate'],'actions':sorted(cases),'views':len(rows),'groups_per_view':len(GROUPS),
         'missing_native_part_candidates':missing, 'observations':rows,
         'method':'Original Windows renderer photographed intact, repeated intact, and with one original mesh family hidden at a time. The matching native camera reported renderer instance IDs and metric depth is assessed separately. Hiding geometry can also remove its shadow. A candidate discrepancy needs inspection of both images and the visibility mask. Digging uses a low-stamina setup. The treat uses ordinary steering toward the child after an earned reward.'}
    (args.candidate/'dog-motion-comparison.json').write_text(json.dumps(out,indent=2)+'\n')
    font=ImageFont.load_default(size=17)
    board=Image.new('RGB',(660,39+len(plates)*178),'#172028')
    pen=ImageDraw.Draw(board)
    for x,text in ((6,'DOGWALK v1.0.4'),(336,'Isaac Sim')):
        pen.text((x,6),text,font=font,fill='white')
    for i,(name,angle,original,native) in enumerate(plates):
        y=35+178*i
        pen.text((6,y),f'{name.replace("-"," ")} · {angle}',font=font,fill='white')
        for x,img in ((0,original),(330,native)):
            shot=Image.fromarray(img.astype('uint8'))
            shot.thumbnail((325,150),Image.Resampling.LANCZOS)
            board.paste(shot,(x+(325-shot.width)//2,y+24))
    board.save(args.candidate/'dog-motion-comparison.jpg',quality=93)
    print(len(rows),'matched views,',len(missing),'candidate missing-part observations')


if __name__=='__main__':main()
