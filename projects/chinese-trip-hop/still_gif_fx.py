#!/usr/bin/env python3
"""Real-source still FX and decoded-GIF post pass, adapted from La Luna Rev4."""
import argparse, hashlib, json, math, subprocess, sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageSequence

PIN="514ae9945498abca7c295a589694444abda76939"
FPS=24
W,H=1280,720
CHOICES={
    "G001":{"asset":"art-06","role":"Wet railway platform","fx":{"FX2-MOTION-003":[.10,.66,.53,.98],"FX2-SURFACE-023":[.10,.66,.53,.98],"FX2-ATM-021":[.52,.04,.99,.48]},"gif":"FX2-ATM-002","gif_roi":[.57,.07,.98,.70],"gif_opacity":.32},
    "G002":{"asset":"art-33","role":"Boots beside puddles","fx":{"FX2-MOTION-003":[.49,.73,.99,.99],"FX2-SURFACE-022":[.49,.73,.99,.99],"FX2-ATM-021":[.50,.03,.99,.39]},"gif":"FX2-ATM-001","gif_roi":[.58,.04,.99,.42],"gif_opacity":.38},
    "G003":{"asset":"art-02","role":"Firelit interior","fx":{"FX2-LIGHT-023":[.00,.12,.30,.88],"FX2-LIGHT-001":[.00,.12,.30,.88]},"gif":"FX2-FIRE-002","gif_roi":[.00,.22,.22,.78],"gif_opacity":.50},
}
def sha(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for chunk in iter(lambda:f.read(1048576),b""):h.update(chunk)
    return h.hexdigest()
def write(p,x):p.write_text(json.dumps(x,indent=2)+"\n")
def probe(p):
    return json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(p)]))
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--engine",type=Path,required=True);p.add_argument("--source",type=Path,required=True)
    p.add_argument("--shot",choices=CHOICES,required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    assert subprocess.check_output(["git","-C",str(a.engine),"rev-parse","HEAD"],text=True).strip()==PIN
    sys.path.insert(0,str(a.engine))
    from render.godrender_runtime import manifest_load,render_one
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    from general.reusable.tools.scene_coverage import draft,required,inventory,validate
    c=CHOICES[a.shot]
    inv=json.loads((a.source/"SOURCE_INVENTORY.json").read_text())
    row=next(x for x in inv["images"] if x["id"]==c["asset"])
    assert row["kind"]=="standalone" and sha(a.source/row["path"])==row["sha256"]
    shot={"id":a.shot,"mode":"still_fx","seconds":4,"start_frame":0,"image":{"path":row["path"],"sha256":row["sha256"]},
          "fx_ids":list(c["fx"]),"camera_move":[[1.01,.5,.5],[1.035,.50,.50]],
          "fx_regions":{k:{"roi":v,"strength":.72 if "MOTION" in k else .45,"opacity":.72 if "MOTION" in k else .40} for k,v in c["fx"].items()}}
    need=required(shot)
    exclusions={k:{"status":"excluded","reason":"Not consumed in the selected native still base shot; the separate decoded-GIF post layer has its own execution receipt."} for k in inventory() if k not in need}
    plan=draft(shot,exclusions);validate(plan,shot)
    manifest={"schema":"godrender.production.v1","fps":FPS,"width":W,"height":H,"fixture":False,"human_visual_approval":False,"shots":[shot],"scene_coverage":{a.shot:plan}}
    mp=a.out/"manifest.json";write(mp,manifest)
    data=manifest_load(mp,a.source)
    base=a.out/"base";rec=render_one(data,shot,a.source,base)
    original=base/(a.shot+".mp4")
    assert rec["nonidentical_frames"]>0 and rec["source_main_sha"]==PIN
    # Same real GIF generation + decoding route used in La Luna Rev4.
    ledger=a.out/"GIF_EXECUTION_LEDGER.json"
    executor=FXExecutor(seed=302,ledger_path=ledger,consumer="chinese_still_gif_pass")
    seq=[]
    for i in range(48):
        ctx=FXContext(t=i/12,duration=4,frame_index=i,fps=12,energy=.55,transient=.2)
        frame=executor.apply_frame(c["gif"],np.zeros((360,640,3),np.uint8),ctx,{"strength":.65})
        # Fade at the cycle boundary for a seamless loop.
        frame=np.uint8(frame.astype(np.float32)*(max(0.0,math.sin(math.pi*i/47))**.5))
        seq.append(Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
    gif=a.out/(a.shot+"_still_fx.gif")
    seq[0].save(gif,save_all=True,append_images=seq[1:],duration=83,loop=0,optimize=False)
    with Image.open(gif) as im:
        decoded=[cv2.cvtColor(np.array(f.convert("RGB")),cv2.COLOR_RGB2BGR) for f in ImageSequence.Iterator(im)]
    unique=len({hashlib.sha256(f.tobytes()).hexdigest() for f in decoded})
    assert len(decoded)>=12 and unique>10 and ledger.is_file()
    cap=cv2.VideoCapture(str(original));assert cap.isOpened()
    out=a.out/(a.shot+"_gif_fx.mp4")
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(out)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    x0,y0,x1,y1=[round(v*s) for v,s in zip(c["gif_roi"],[W,H,W,H])]
    changed=0
    try:
        for i in range(rec["frames"]):
            ok,f=cap.read();assert ok and f.shape==(H,W,3)
            crop=f[y0:y1,x0:x1];before=crop.copy()
            layer=cv2.resize(decoded[(i//2)%len(decoded)],(x1-x0,y1-y0)).astype(np.float32)/255
            # Feather the rectangle edges to avoid a visible overlay boundary.
            yy,xx=np.mgrid[0:y1-y0,0:x1-x0].astype(np.float32)
            edge=np.minimum(np.minimum(xx,(x1-x0)-1-xx),np.minimum(yy,(y1-y0)-1-yy))
            matte=np.clip(edge/18,0,1)[...,None]
            crop[:]=np.uint8(np.clip(255-(255-crop.astype(np.float32))*(1-layer*matte*c["gif_opacity"]),0,255))
            changed+=int(np.any(crop!=before))
            proc.stdin.write(f.tobytes())
    finally:
        cap.release();proc.stdin.close()
    assert proc.wait()==0
    stream=next(s for s in probe(out)["streams"] if s["codec_type"]=="video")
    assert int(stream["nb_read_frames"])==rec["frames"] and changed>0
    write(a.out/"GIF_RECEIPT.json",{"status":"TECHNICAL_GIF_FX_PASS_VISUAL_REVIEW_PENDING","shot":a.shot,"role":c["role"],"source_sha256":row["sha256"],"runtime_commit":PIN,
        "native_base_sha256":sha(original),"native_base_receipt":rec,"gif_effect":c["gif"],"gif_sha256":sha(gif),"gif_decoded_frames":len(decoded),"unique_gif_frames":unique,"gif_changed_frames":changed,
        "gif_roi":c["gif_roi"],"gif_opacity":c["gif_opacity"],"composite":"decoded GIF screen blend, feathered ROI","frames":rec["frames"],"output_sha256":sha(out),"ledger_sha256":sha(ledger),"human_visual_approval":False})
    print("STILL GIF FX PASS",a.shot,c["asset"],c["gif"],changed,sha(out))
if __name__=="__main__":main()
