"""Scene 01 production orchestration; uses native GodRender render and FX APIs.
No engine changes; these are authored shot parameters and workprint packaging."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, subprocess, sys, math
from pathlib import Path
import cv2, numpy as np
from render.godrender_runtime import render_one, assemble, manifest_load, sha256, SCHEMA
from general.reusable.tools.specialist_contract import verify_receipt
from general.reusable.fx_v2.executor import FXExecutor
from general.reusable.fx_v2.runtime import FXContext
PROJECT=Path("projects/american-empire")
PLAN=json.loads((PROJECT/"SCENE01_WORKPRINT_PLAN.json").read_text())
def jread(p): return json.loads(Path(p).read_text())
def write(p,x): Path(p).parent.mkdir(parents=True,exist_ok=True);Path(p).write_text(json.dumps(x,indent=2)+"\n")
def run(*args): subprocess.run([str(a) for a in args],check=True,timeout=900)
def read_art(directory,name,receipt_type=None):
    p=directory/name
    r=jread(p/"receipt.json")
    verify_receipt(r,r,p)
    return p,r
def prepare(source,out):
    out.mkdir(parents=True,exist_ok=True)
    for row in PLAN["rows"]:
        n=row["candidate"]
        p,r=read_art(source/"flux",row["artifact"])
        assert r["run_id"]==PLAN["picture_source_run"] and r["source_commit"]==row["source_commit"] and r["request_id"]==row["source_request"] and sha256(p/"generated.png")==row["sha256"]
        target=out/"images"/n;target.mkdir(parents=True)
        shutil.copyfile(p/"generated.png",target/"generated.png")
        shutil.copyfile(p/"receipt.json",target/"flux-receipt.json")
        for provider in ("depth-anything","sam2"):
            d=source/"spatial"/row["spatial_artifact"]/provider
            if not d.is_dir():
                assert provider=="sam2" and row["subject_box"] is None
                continue
            sr=jread(d/"receipt.json")
            verify_receipt(sr,sr,d)
            assert sr["run_id"]==PLAN["spatial_source_run"] and sr["source_commit"]==PLAN["spatial_source_commit"] and sr["source_sha256"]==row["sha256"]
            shutil.copytree(d,target/provider)
    for cue in PLAN["cues"]:
        p,r=read_art(source/"dialogue",cue["artifact"])
        assert r["run_id"]==cue["source_run"] and r["source_commit"]==cue["source_commit"] and r["request_id"]==cue["candidate"]["request_id"] and sha256(p/"stem.wav")==cue["sha256"]
        target=out/"dialogue"/cue["id"];target.mkdir(parents=True)
        shutil.copyfile(p/"stem.wav",target/"stem.wav");shutil.copyfile(p/"receipt.json",target/"receipt.json")
        assert float(r["media"]["duration_seconds"])<=cue["end"]-cue["start"]+.001
    write(out/"plan.json",PLAN)
    print("All 10 FLUX, 18 spatial sidecars and 7 dialogue receipts checked.")
def animate(source,shotid,out):
    row=next(s for s in PLAN["shots"] if s["id"]==shotid)
    art=source/"images"/row["candidate"]
    pic=art/"generated.png"
    receipt=jread(art/"flux-receipt.json")
    assert sha256(pic)==receipt["outputs"]["generated.png"]
    spatial={}
    for p,n in (("depth-anything","depth.png"),("sam2","mask.png")):
        d=art/p
        if d.is_dir() and (p!="sam2" or row["use_mask"]):
            r=jread(d/"receipt.json");verify_receipt(r,r,d)
            assert r["source_sha256"]==sha256(pic)
            spatial[p]=(d/n,r)
    out.mkdir(parents=True,exist_ok=True);base=out/"native_base"
    shot={"id":shotid,"mode":"still_fx","seconds":row["seconds"],"image":{"path":str(pic.relative_to(source)),"sha256":sha256(pic)},"fx_ids":[]}
    native=render_one({"width":512,"height":512,"fps":24},shot,source,base,spatial=spatial)
    assert native["frames"]==row["end_frame"]-row["start_frame"]+1
    fx=FXExecutor(consumer="ae_scene01_director_fx")
    original=cv2.imread(str(pic));protect=np.zeros((512,512),np.float32)
    if row["use_mask"]:
        m=cv2.imread(str(art/"sam2"/"mask.png"),cv2.IMREAD_GRAYSCALE)
        protect=cv2.GaussianBlur(cv2.dilate(m,np.ones((9,9),np.uint8)).astype(np.float32)/255,(0,0),2.5)
    def roi_mask(roi):
        x0,y0,x1,y1=roi;m=np.zeros((512,512),np.float32)
        m[int(y0*512):int(y1*512),int(x0*512):int(x1*512)]=1
        return m
    rain_mask=roi_mask(row["rain_roi"])*(1-protect)
    lamp_mask=roi_mask(row["lamp_roi"]) if row["lamp_roi"] else None
    cap=cv2.VideoCapture(str(base/(shotid+".mp4")))
    target=out/(shotid+".mp4")
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","1280x720","-r","24","-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","17","-pix_fmt","yuv420p","-movflags","+faststart",str(target)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    effects=set();first=None;changed=0
    def blend(a,b,m):return np.rint(a*(1-m[...,None])+b*m[...,None]).clip(0,255).astype(np.uint8)
    try:
        for i in range(native["frames"]):
            ok,f=cap.read()
            if not ok:raise RuntimeError("native base truncated")
            ctx=FXContext(t=i/24,duration=row["seconds"],frame_index=i,fps=24,energy=.35,transient=.1)
            exterior=shotid in ("S01","S02")
            # Native FX are composited only inside director-authored regions.
            fxframe=fx.apply_frame("FX2-ATM-002",f,ctx,params={"roi":row["rain_roi"],"strength":.36 if exterior else .17})
            f=blend(f,fxframe,rain_mask*(.53 if exterior else .35));effects.add("FX2-ATM-002")
            if exterior:
                fxframe=fx.apply_frame("FX2-ATM-001",f,ctx,params={"roi":[0,0,1,.53],"strength":.52})
                f=blend(f,fxframe,roi_mask([0,0,1,.53])*.75);effects.add("FX2-ATM-001")
                fxframe=fx.apply_frame("FX2-SURFACE-023",f,ctx)
                f=blend(f,fxframe,roi_mask([0,.54,1,1])*.6);effects.add("FX2-SURFACE-023")
            elif lamp_mask is not None:
                fxframe=fx.apply_frame("FX2-LIGHT-001",f,ctx,params={"roi":row["lamp_roi"],"strength":.9})
                f=blend(f,fxframe,lamp_mask);effects.add("FX2-LIGHT-001")
            # The screenplay's single motivated lightning event at 58.35s.
            if shotid=="S09":
                t=(row["start_frame"]+i)/24
                pulse=math.exp(-abs(t-58.35)*15)+.38*math.exp(-abs(t-58.48)*21)
                if pulse>.01:
                    fxframe=fx.apply_frame("FX2-LIGHT-025",f,FXContext(t=.5,duration=1,frame_index=i,fps=24,energy=1,transient=1))
                    f=blend(f,fxframe,np.full((512,512),min(.9,pulse),np.float32));effects.add("FX2-LIGHT-025")
                    # A source-motivated exposure envelope, not geometry distortion.
                    f=np.clip(f.astype(np.float32)*(1+.32*pulse)+12*pulse,0,255).astype(np.uint8)
            y=row["crop_y"];f=cv2.resize(f[y:y+288,:],(1280,720),interpolation=cv2.INTER_CUBIC)
            if shotid=="S12":
                t=i/24
                if t>4.5:f=np.rint(f*max(0,(row["seconds"]-t)/2.5)).astype(np.uint8)
            if first is None:first=f.copy()
            elif float(np.mean(cv2.absdiff(f,first)))>.25:changed+=1
            proc.stdin.write(f.tobytes())
        proc.stdin.close()
        assert proc.wait(timeout=120)==0 and changed>0
    except BaseException:
        proc.kill();proc.wait();raise
    finally:cap.release()
    final={**native,"video":target.name,"video_sha256":sha256(target),"nonidentical_frames":changed,"fx_executed":sorted(effects),"base_video_sha256":native["video_sha256"],"director_crop":[0,row["crop_y"],512,288],"production_status":"review_candidate","director_note":row["note"],"native_base_receipt":native}
    write(out/(shotid+".receipt.json"),final)
    shutil.rmtree(base)
    print("AE animated shard",shotid,final["frames"],final["nonidentical_frames"],final["video_sha256"],final["fx_executed"])
def srt_time(t):
    ms=round(t*1000);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
def finish(source,shards,sound,out):
    # Assemble the new environmental score-free workprint; private original music remains separate.
    out.mkdir(parents=True,exist_ok=True)
    st=[]
    env=source/"environment";env.mkdir(exist_ok=True)
    for cue in PLAN["sound_cues"]:
        d=sound/("ae-scene01-sfx-"+cue["id"])
        r=jread(d/"receipt.json");verify_receipt(r,r,d)
        assert r["provider"]=="mmaudio" and r["prompt"]==cue["prompt"]
        shotfile=shards/cue["shot"]/(cue["shot"]+".mp4")
        assert r["source_sha256"]==sha256(shotfile)
        shutil.copyfile(d/"stem.wav",env/(cue["id"]+".wav"))
    # The long ambience beds are loops of the verified new neural ambience clips, with restrained fades.
    for label,length,fadein,fadeout in (("rain-exterior",12,0.1,1.5),("rain-interior",69.0,1.5,2.0)):
        p=env/(label+".wav");q=env/(label+"-loop.wav")
        run("ffmpeg","-v","error","-y","-stream_loop","-1","-i",p,"-t",length,"-af",f"aresample=48000,afade=t=in:st=0:d={fadein},afade=t=out:st={length-fadeout}:d={fadeout},volume=-16dB","-ac",2,"-c:a","pcm_s16le",q)
    bed=env/"bed.wav"
    run("ffmpeg","-v","error","-y","-i",env/"rain-exterior-loop.wav","-i",env/"rain-interior-loop.wav","-filter_complex","[0:a]apad=whole_dur=80[a];[1:a]adelay=11000:all=1,apad=whole_dur=80[b];[a][b]amix=inputs=2:normalize=0:duration=longest,atrim=duration=80[o]","-map","[o]","-c:a","pcm_s16le",bed)
    def asset(p):return {"path":str(p.relative_to(source)),"sha256":sha256(p)}
    for c in PLAN["cues"]:
        st.append({**asset(source/"dialogue"/c["id"]/"stem.wav"),"start_ms":round(c["start"]*1000),"gain_db":c["gain_db"]})
    for label,ms,gain in (("phone",12500,-12),("thunder",58350,-10)):
        st.append({**asset(env/(label+".wav")),"start_ms":ms,"gain_db":gain})
    caps=source/"captions.srt"
    caps.write_text("\n\n".join(f"{i}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n{(c['speaker']+': ') if c['speaker'] else ''}{c['text']}" for i,c in enumerate(PLAN["captions"],1))+"\n",encoding="utf-8")
    doc={"schema":SCHEMA,"fps":24,"width":1280,"height":720,"fixture":False,"usage":"noncommercial_evaluation","audio":asset(bed),"audio_stems":st,"captions":asset(caps),"shots":[],"transitions":[],"original_score_mix":"PENDING_PRIVATE_MIX","human_visual_approval":False}
    for s in PLAN["shots"]:
        # Native assembly consumes verified finished shot shards; no previous film inputs.
        pic=source/"images"/s["candidate"]/"generated.png"
        doc["shots"].append({"id":s["id"],"seconds":s["seconds"],"mode":"still_fx","image":asset(pic),"fx_ids":[]})
    write(source/"manifest.json",doc)
    doc=manifest_load(source/"manifest.json",source)
    receipt=assemble(doc,source,shards,out)
    assert receipt["frames_expected"]==1920 and not receipt["fixture"]
    run("ffmpeg","-v","error","-xerror","-i",out/"godrender_review.mp4","-f","null","-")
    meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-show_format","-of","json",str(out/"godrender_review.mp4")]))
    video=next(x for x in meta["streams"] if x["codec_type"]=="video")
    assert int(video["nb_read_frames"])==1920 and video["width"]==1280 and video["height"]==720
    receipt["original_score_mix"]="PENDING_PRIVATE_MIX";receipt["review_issues"]=PLAN["review_issues"];receipt["decoded_frames"]=1920;receipt["ffprobe"]=meta
    write(out/"render_receipt.json",receipt)
    shutil.copyfile(source/"manifest.json",out/"manifest.json")
    print("AE NEW 80-SECOND WORKPRINT PASS",receipt["sha256"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("action",choices=["prepare","animate","finish"]);p.add_argument("--source",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--shot");p.add_argument("--shards",type=Path);p.add_argument("--sound",type=Path);a=p.parse_args()
    if a.action=="prepare":prepare(a.source,a.out)
    elif a.action=="animate":animate(a.source,a.shot,a.out)
    else:finish(a.source,a.shards,a.sound,a.out)
