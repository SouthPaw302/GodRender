#!/usr/bin/env python3
"""Full-track review workprint; native PR 26 shot/transition runtime plus verified still GIF layers."""
import argparse, hashlib, json, math, shutil, subprocess, sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageSequence
PIN="514ae9945498abca7c295a589694444abda76939"
W,H,FPS=1280,720,24
ORDER=[15,5,13,2,12,9,27,31,10,29,23,14,8,11,6,7,3,18,28,30,16,33,12,5,9,23,6,29,15,10,28,17,26,32,20,19,21,22,32,26,20,32]
# Director-authored, source-specific output-space regions, not a global overlay.
FOG={15:[.16,.04,.99,.54],3:[.56,.02,.99,.42],7:[.42,.08,.99,.65],8:[.25,.06,.99,.43],9:[.50,.10,.99,.57],11:[.51,.05,.99,.59],13:[.46,.03,.99,.57],14:[.67,.05,.99,.50],17:[.05,.04,.40,.54],18:[.40,.04,.99,.57],19:[.45,.08,.99,.55],20:[.10,.13,.99,.64],21:[.52,.08,.99,.53],22:[.54,.05,.99,.52],23:[.49,.04,.99,.50],26:[.12,.07,.99,.57],28:[.51,.07,.99,.63],30:[.53,.06,.99,.51],32:[.02,.04,.99,.68],33:[.58,.04,.99,.42],6:[.55,.06,.99,.48]}
LIGHT={2:[.0,.12,.29,.88],5:[.02,.32,.60,.95],12:[.04,.12,.45,.83],16:[.65,.34,.99,.97],27:[.00,.18,.30,.80],29:[.02,.10,.28,.76],31:[.10,.14,.72,.85],10:[.01,.02,.23,.44],9:[.06,.02,.25,.26],11:[.03,.02,.28,.27],13:[.0,.0,.23,.25],23:[.12,.10,.39,.66]}
WATER={6:[.10,.66,.53,.98],33:[.49,.73,.99,.99]}
GIF={2:("FX2-FIRE-002",[.0,.22,.22,.78],.50),6:("FX2-ATM-002",[.57,.07,.98,.70],.32),7:("FX2-ATM-001",[.50,.12,.99,.68],.32),18:("FX2-ATM-001",[.53,.06,.99,.48],.30),23:("FX2-ATM-001",[.53,.05,.99,.44],.28),26:("FX2-ATM-001",[.17,.12,.99,.52],.24),28:("FX2-ATM-001",[.52,.12,.99,.61],.32),32:("FX2-ATM-001",[.12,.13,.96,.63],.24),33:("FX2-ATM-001",[.58,.04,.99,.42],.38)}
def sha(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for c in iter(lambda:f.read(1048576),b""): h.update(c)
    return h.hexdigest()
def dump(p,x):p.write_text(json.dumps(x,indent=2)+"\n")
def load(p):return json.loads(p.read_text())
def probe(p):return json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_format","-show_streams","-of","json",str(p)]))
def run(*args):subprocess.run(args,check=True)
def exact_engine(p):
    assert subprocess.check_output(["git","-C",str(p),"rev-parse","HEAD"],text=True).strip()==PIN
    sys.path.insert(0,str(p))
def plan(a):
    from render.godrender_runtime import manifest_load
    from general.reusable.tools.scene_coverage import draft,required,inventory,validate
    a.out.mkdir(parents=True,exist_ok=True)
    inv=load(a.source/"SOURCE_INVENTORY.json"); beat=load(a.evidence/"beat-this.json"); sr=load(a.evidence/"source_receipt.json")
    assert beat["engine"]=="beat_this_onnx" and not beat["model_resolution"]["used_fallback"]
    assert sr["source_commit"]=="6edd3a7d521cc47fa3c9dbde7f3404cfe98c88b1"
    assert beat["source_sha256"]==sr["audio_sha256"]==inv["audio"]["sha256"]
    by={int(r["id"].split("-")[1]):r for r in inv["images"] if r["kind"]=="standalone"}
    assert set(ORDER)==set(by)
    assets={};originals={}
    def stage(row,asset=None):
        src=a.source/row["path"];assert sha(src)==row["sha256"]
        dest=a.out/row["path"];dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
        if asset==19:
            # The sole 2:1 source is center-cropped to 16:9, never stretched.
            im=Image.open(src).convert("RGB"); w,h=im.size; cw=round(h*16/9); x=(w-cw)//2
            dest=a.out/"derived/art-19-16x9.png";dest.parent.mkdir(exist_ok=True);im.crop((x,0,x+cw,h)).save(dest)
            originals[str(asset)]={"original_sha256":row["sha256"],"derived_sha256":sha(dest),"derivation":"center crop to 16:9; original unchanged","crop":[x,0,x+cw,h]}
        return {"path":str(dest.relative_to(a.out)),"sha256":sha(dest)}
    for i in set(ORDER):assets[i]=stage(by[i],i)
    audio=stage(inv["audio"]); duration=float(sr["audio_probe"]["format"]["duration"]);total=round(duration*FPS)
    # Preserve the proved opening cut, then choose measured downbeats with variable target lengths.
    bounds=[0,120,225,346]
    down=[round(float(x)*FPS) for x in beat["downbeat_positions_seconds"]]
    beats=[round(float(x)*FPS) for x in beat["beat_positions_seconds"]]
    n=len(ORDER); unmetered=[]
    for i in range(4,n):
        prev=bounds[-1];remain=n-i
        target=prev+(total-prev)/(remain+1)
        candidates=[x for x in down if prev+round(3.6*FPS)<=x<=min(prev+round(11*FPS),total-remain*round(3.6*FPS))]
        if not candidates:candidates=[x for x in beats if prev+round(3.6*FPS)<=x<=min(prev+round(11*FPS),total-remain*round(3.6*FPS))]
        if candidates:
            bounds.append(min(candidates,key=lambda x:abs(x-target)))
        else:
            # Beat This supplies no beat markers in the quiet trailing passage.
            # Use an authored frame boundary, never synthesize a beat observation.
            if prev < max(beats)-round(11*FPS):raise RuntimeError("Unexpected gap inside measured beat section")
            lo=prev+round(3.6*FPS);hi=min(prev+round(11*FPS),total-remain*round(3.6*FPS))
            assert lo<=hi
            cut=min(max(round(target),lo),hi);bounds.append(cut);unmetered.append(cut)
    bounds.append(total);assert len(bounds)==n+1
    shots=[];post={};cat=inventory();plans={}
    for ix,num in enumerate(ORDER):
        sid=f"S{ix+1:03}"; effects={}
        def fx(k,roi,s,o):effects[k]={"roi":roi,"strength":s,"opacity":o}
        if num in FOG:fx("FX2-ATM-021",FOG[num],.40,.28)
        if num in LIGHT:fx("FX2-LIGHT-001",LIGHT[num],.46,.30)
        if num==2:fx("FX2-LIGHT-023",LIGHT[num],.45,.40)
        if num in WATER:
            fx("FX2-MOTION-003",WATER[num],.72,.72)
            fx("FX2-SURFACE-023",WATER[num],.45,.40)
        if num in (20,21,22,26,32):fx("FX2-LIGHT-002",[.42,.0,.99,.36],.30,.20)
        if not effects:fx("FX2-ATM-021",[.56,.02,.99,.42],.25,.15)
        move=[[1.012,.5,.5],[1.052,.5,.5]] if ix%3!=1 else [[1.052,.5,.5],[1.012,.5,.5]]
        if ix==0:move=[[1.01,.50,.50],[1.065,.52,.49]]
        if ix==1:move=[[1.025,.48,.52],[1.075,.46,.53]]
        if ix==2:move=[[1.015,.50,.50],[1.07,.49,.49]]
        shot={"id":sid,"mode":"still_fx","seconds":(bounds[ix+1]-bounds[ix])/FPS,"start_frame":bounds[ix],"image":assets[num],"fx_ids":list(effects),"fx_regions":effects,"camera_move":move}
        assert 3<=shot["seconds"]<=15
        need=required(shot)
        dispositions={k:{"status":"excluded","reason":"Not consumed by this director-selected native still shot; specialist/GIF or film-wide operations require independent receipts."} for k in cat if k not in need}
        p=draft(shot,dispositions);validate(p,shot);plans[sid]=p;shots.append(shot)
        if num in GIF:
            effect,roi,opacity=GIF[num];post[sid]={"effect":effect,"roi":roi,"opacity":opacity}
    transitions=[{"id":"FX2-TRANS-032","joins":[{"shot_id":f"S{x:03}","frames":16} for x in (5,9,16,24,30)]},{"id":"FX2-TRANS-031","joins":[{"shot_id":f"S{x:03}","frames":20} for x in (12,22,32,39)]}]
    d={"schema":"godrender.production.v1","fps":FPS,"width":W,"height":H,"seed":302,"fixture":False,"human_visual_approval":False,"audio":audio,"audio_controls":beat["audio_controls"],"shots":shots,"scene_coverage":plans,"transitions":transitions}
    dump(a.out/"manifest.json",d);manifest_load(a.out/"manifest.json",a.out)
    dump(a.out/"direction.json",{"status":"DIRECTOR_WORKPRINT_NOT_FINAL","runtime":PIN,"source_analysis_sha256":sha(a.evidence/"beat-this.json"),"duration_seconds":duration,"frames":total,"asset_sequence":ORDER,"boundaries":bounds,"gif_plan":post,"derived_assets":originals,"lyric_timing":"Narrative follows supplied lyrics; exact vocal alignment not yet verified.","cut_basis":"Opening proof timing then measured downbeats/beat fallback; authored unmetered tail where measured beat data ends","unmetered_tail_boundaries":unmetered,"recipe":"Second Brain RCP-RAINY-WATERFRONT; localized water, rain, fog, practical light; still GIF overlays only on selected regions"})
    print("FULL WORKPRINT PLAN PASS",len(shots),total,len(post),len(set(ORDER)))
def gif_layer(effect,folder):
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    folder.mkdir(parents=True,exist_ok=True);p=folder/(effect+".gif");ledger=folder/(effect+".ledger.json")
    if not p.exists():
        executor=FXExecutor(seed=302,ledger_path=ledger,consumer="native_full_workprint_gif")
        seq=[]
        for i in range(48):
            ctx=FXContext(t=i/12,duration=4,frame_index=i,fps=12,energy=.55,transient=.2)
            f=executor.apply_frame(effect,np.zeros((360,640,3),np.uint8),ctx,{"strength":.65})
            f=np.uint8(f.astype(np.float32)*max(0,math.sin(math.pi*i/47))**.5)
            seq.append(Image.fromarray(cv2.cvtColor(f,cv2.COLOR_BGR2RGB)))
        seq[0].save(p,save_all=True,append_images=seq[1:],duration=83,loop=0,optimize=False)
    with Image.open(p) as im:frames=[cv2.cvtColor(np.array(f.convert("RGB")),cv2.COLOR_RGB2BGR) for f in ImageSequence.Iterator(im)]
    unique=len({hashlib.sha256(f.tobytes()).hexdigest() for f in frames});assert len(frames)>=12 and unique>10
    return frames,{"effect":effect,"gif_sha256":sha(p),"gif_frames":len(frames),"unique_frames":unique,"ledger_sha256":sha(ledger),"gif_file":p.name,"ledger_file":ledger.name}
def post_shot(base,out,rec,spec,folder):
    seq,evidence=gif_layer(spec["effect"],folder)
    x0,y0,x1,y1=[round(v*s) for v,s in zip(spec["roi"],[W,H,W,H])]
    yy,xx=np.mgrid[0:y1-y0,0:x1-x0].astype(np.float32);edge=np.minimum(np.minimum(xx,x1-x0-1-xx),np.minimum(yy,y1-y0-1-yy))
    matte=np.clip(edge/18,0,1)[...,None]*spec["opacity"]
    layers=[cv2.resize(f,(x1-x0,y1-y0)).astype(np.float32)/255*matte for f in seq]
    cap=cv2.VideoCapture(str(base));assert cap.isOpened()
    proc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(out)],stdin=subprocess.PIPE)
    changed=0
    try:
        for i in range(rec["frames"]):
            ok,f=cap.read();assert ok and f.shape==(H,W,3)
            crop=f[y0:y1,x0:x1];before=crop.copy();crop[:]=np.uint8(np.clip(255-(255-crop.astype(np.float32))*(1-layers[(i//2)%len(layers)]),0,255));changed+=int(np.any(crop!=before));proc.stdin.write(f.tobytes())
    finally:cap.release();proc.stdin.close()
    assert proc.wait()==0 and changed>0
    s=next(s for s in probe(out)["streams"] if s["codec_type"]=="video");assert int(s["nb_read_frames"])==rec["frames"]
    return {**evidence,"changed_frames":changed,"roi":spec["roi"],"opacity":spec["opacity"],"base_sha256":sha(base),"output_sha256":sha(out),"frames":rec["frames"]}
def batch(a):
    from render.godrender_runtime import manifest_load,render_one,verify_shard
    d=manifest_load(a.source/"manifest.json",a.source);di=load(a.source/"direction.json")
    a.out.mkdir(parents=True,exist_ok=True)
    for i,shot in enumerate(d["shots"]):
        if i%20!=a.worker:continue
        sid=shot["id"];folder=a.out/sid;folder.mkdir(exist_ok=True)
        rec=render_one(d,shot,a.source,folder);base=folder/(sid+".mp4");verify_shard(d,shot,rec,base,PIN)
        assert rec["nonidentical_frames"]>0
        if sid in di["gif_plan"]:
            post=folder/(sid+"_gif.mp4");r=post_shot(base,post,rec,di["gif_plan"][sid],a.out/"gif");dump(folder/"gif_receipt.json",r)
        print("FULL SHOT PASS",sid,rec["frames"],"GIF" if sid in di["gif_plan"] else "native",flush=True)
def finish(a):
    from render.godrender_runtime import manifest_load,verify_shard
    from render.film_transitions import transition_plan,render_picture
    from general.reusable.tools.scene_coverage import receipt as coverage_receipt
    d=manifest_load(a.source/"manifest.json",a.source);di=load(a.source/"direction.json")
    a.out.mkdir(parents=True,exist_ok=True);clips=[];receipts=[];gifs=[]
    for i,shot in enumerate(d["shots"]):
        sid=shot["id"];parent=a.shards/f"chinese-full-shards-{i%20}";folder=parent/sid
        base=folder/(sid+".mp4");r=load(folder/(sid+".receipt.json"));verify_shard(d,shot,r,base,PIN)
        assert r["scene_coverage"]==coverage_receipt(d["scene_coverage"][sid],shot,r)
        final=base
        if sid in di["gif_plan"]:
            g=load(folder/"gif_receipt.json");final=folder/(sid+"_gif.mp4")
            assert g["base_sha256"]==r["video_sha256"] and g["output_sha256"]==sha(final) and g["changed_frames"]>0 and g["frames"]==r["frames"]
            assert sha(parent/"gif"/g["gif_file"])==g["gif_sha256"] and sha(parent/"gif"/g["ledger_file"])==g["ledger_sha256"]
            gifs.append({"shot":sid,**g})
        clips.append((sid,final,r["frames"]));receipts.append(r)
    joins=transition_plan(d["transitions"],[(sid,n) for sid,_,n in clips])
    picture=a.out/"picture.mp4"
    executed=render_picture(clips,joins,width=W,height=H,fps=FPS,output=picture,seed=302,ledger=a.out/"TRANSITION_EXECUTION_LEDGER.json")
    final=a.out/"Remember_This_Song_Workprint_720p.mp4";audio=a.source/d["audio"]["path"]
    assert sha(audio)==d["audio"]["sha256"]
    run("ffmpeg","-v","error","-y","-i",str(picture),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","320k","-t",f"{di['frames']/FPS:.9f}","-movflags","+faststart",str(final))
    run("ffmpeg","-v","error","-xerror","-i",str(final),"-f","null","-")
    p=probe(final);v=next(s for s in p["streams"] if s["codec_type"]=="video");au=next(s for s in p["streams"] if s["codec_type"]=="audio")
    assert int(v["nb_read_frames"])==di["frames"] and abs(float(au["duration"])-di["frames"]/FPS)<.10
    # Technical QC only; no artistic approval.
    dump(a.out/"FULL_WORKPRINT_RECEIPT.json",{"status":"TECHNICAL_FULL_WORKPRINT_PASS_VISUAL_REVIEW_PENDING","runtime_commit":PIN,"file":final.name,"sha256":sha(final),"frames":di["frames"],"seconds":di["frames"]/FPS,"original_audio_sha256":sha(audio),"shot_count":len(clips),"gif_count":len(gifs),"transitions":executed,"native_shots":receipts,"gif_receipts":gifs,"human_visual_approval":False,"production_complete":False,"lyric_timing":di["lyric_timing"]})
    dump(a.out/"ffprobe.json",p);shutil.copy2(a.source/"direction.json",a.out/"direction.json");picture.unlink()
    run("ffmpeg","-v","error","-y","-i",str(final),"-vf","fps=1/10,scale=320:180,tile=5x6","-frames:v","1",str(a.out/"contact-sheet.jpg"))
    print("FULL WORKPRINT PASS",len(clips),di["frames"],len(gifs),len(executed),sha(final))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["plan","batch","finish"]);p.add_argument("--engine",type=Path,required=True);p.add_argument("--source",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--evidence",type=Path);p.add_argument("--worker",type=int);p.add_argument("--shards",type=Path)
    a=p.parse_args();exact_engine(a.engine);{"plan":plan,"batch":batch,"finish":finish}[a.mode](a)
