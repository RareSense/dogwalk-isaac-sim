"""Compare installed ice optics in a close-up and through the real rover camera."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image,ImageDraw,ImageFont
from check_ice_optical_comparison import read_image,trail_mask


def compare_view(game,simulation,visible,hidden):
    reference=json.loads((game/"line-material.json").read_text())
    def render_delta(folder,a,b,c,d):
        on,repeat,off,off_repeat=(read_image(folder,n) for n in (a,b,c,d))
        return (on+repeat-off-off_repeat)/2,np.abs(on-repeat),np.abs(off-off_repeat)
    original,orig_on,orig_off=render_delta(game,"with","repeat","without","without-repeat")
    current,on,off=render_delta(simulation,visible,visible+"-repeat",hidden,hidden+"-repeat")
    height,width=original.shape[:2]
    mask=trail_mask(reference,width,height)
    roi=np.asarray(mask)
    def mean(values):return round(float(values[roi].mean()),5)
    return {"mask_pixels":int(roi.sum()),"mask_bounds":mask.getbbox(),
            "game_signal":mean(np.abs(original)),"native_signal":mean(np.abs(current)),
            "difference_from_game":mean(np.abs(current-original)),
            "repeat_game_on":mean(orig_on),"repeat_game_off":mean(orig_off),
            "repeat_native_on":mean(on),"repeat_native_off":mean(off)}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("game",type=Path);ap.add_argument("game_rover",type=Path)
    ap.add_argument("previous",type=Path);ap.add_argument("current",type=Path)
    args=ap.parse_args()
    path=args.current/"ice-optics"
    probe=json.loads((path/"installed-probe.json").read_text())
    views={
        "previous_close":compare_view(args.game,args.previous/"ice-optics","native","without"),
        "installed_close":compare_view(args.game,path,"native","without"),
        "installed_rover":compare_view(args.game_rover,path,"rover","rover-without"),
    }
    assert all(v["mask_pixels"]>20 for v in views.values())
    old,new=views["previous_close"]["difference_from_game"],views["installed_close"]["difference_from_game"]
    assert old>0 and probe["points"]==24
    result={"candidate":probe["candidate"],"previous_candidate":json.loads((args.previous/"candidate.json").read_text())["build_id"],
            "method":"For each camera, subtract two no-trail exposures from two exposures with the trail and compare in the original projected trail region, in RGB counts out of 255. The two games have different lighting. Stochastic native repeat variation is reported for both conditions.",
            "views":views,"closeup_error_reduction_percent":round(100*(1-new/old),2),"geometry":probe}
    (args.current/"ice-comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    board=Image.new("RGB",(960,604),"#172028");pen=ImageDraw.Draw(board)
    textfont=ImageFont.load_default(size=17)
    for i,(label,folder,name) in enumerate((("Released game",args.game,"with"),("Earlier Isaac build",args.previous/"ice-optics","native"),("New Isaac build",path,"native"))):
        pic=Image.open(folder/(name+".png")).convert("RGB")
        bounds=views["installed_close"]["mask_bounds"]
        x0,y0,x1,y1=bounds;pic=pic.crop((x0-18,y0-18,x1+18,y1+18));pic.thumbnail((314,190))
        pen.text((i*320+5,34),label,font=textfont,fill="white");board.paste(pic,(i*320+3,61))
    pen.text((6,5),"Same original skating trace, frozen pond close-up",font=textfont,fill="white")
    for i,(title,folder,name) in enumerate((("Released game at rover pose",args.game_rover,"with"),("Installed rover front camera",path,"rover"))):
        img=Image.open(folder/(name+".png")).convert("RGB").resize((480,270),Image.Resampling.LANCZOS)
        pen.text((i*480+6,204),title,font=textfont,fill="white");board.paste(img,(480*i,235))
        x0,y0,x1,y1=views["installed_rover"]["mask_bounds"]
        detail=Image.open(folder/(name+".png")).convert("RGB").crop((x0-14,y0-12,x1+14,y1+12))
        detail.thumbnail((470,91));board.paste(detail,(480*i+6,506))
    board.save(args.current/"ice-comparison.jpg",quality=95)
    print(result["closeup_error_reduction_percent"],views)


if __name__=="__main__":main()
