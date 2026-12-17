#!/usr/bin/env python3
"""R5: localized edit polish against the approved-for-refinement R4 picture."""
import argparse, hashlib, json, os, subprocess, zipfile, shutil
from pathlib import Path
import cv2
import numpy as np
from revision2_depth import boot_engine, load, dump, sha, PIN

W,H,FPS=1280,720,24
HERO={"S018","S032"}
def run(args,**kw):return subprocess.run(args,check=True,**kw)
def probe(p):return json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-show_format","-of","json",str(p)]))
def audio_digest(p):
    return hashlib.sha256(subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-map","0:a:0","-c:a","copy","-f","adts","-"])).hexdigest()
def read_frames(path,start,n):
    c=cv2.VideoCapture(str(path));assert c.isOpened(),str(path)
    c.set(cv2.CAP_PROP_POS_FRAMES,start)
    assert abs(c.get(cv2.CAP_PROP_POS_FRAMES)-start)<.5
    result=[]
    try:
        for _ in range(n):
            ok,f=c.read();assert ok and f.shape==(H,W,3),(str(path),start,n)
            result.append(f)
    finally:c.release()
    return result
def smooth(x):return x*x*(3.0-2.0*x)
def blend(a,b,p,style):
    t=smooth(p)
    # A bounded low-frequency luminance bias, not a second image, warp, or bright flash.
    # The moving timeline plate is always consumed at its original frame number.
    if style=="soft_dissolve":return cv2.addWeighted(a,1-t,b,t,0)
    gray=cv2.cvtColor(b,cv2.COLOR_BGR2GRAY)
    low=cv2.resize(gray,(80,45),interpolation=cv2.INTER_AREA).astype(np.float32)/255
    low=cv2.GaussianBlur(low,(0,0),3)
    contrast=np.clip((low-.45)*1.6,-1,1)
    strength={"steam_luminance":.55,"window_luminance":.32,"warm_luminance":.38}[style]
    weights=np.clip(t+strength*t*(1-t)*contrast,0,1)
    weights=cv2.resize(weights,(W,H),interpolation=cv2.INTER_LINEAR)[:,:,None]
    return np.uint8(np.clip(a.astype(np.float32)*(1-weights)+b.astype(np.float32)*weights+.5,0,255))
def main(a):
    boot_engine(a);cv2.setNumThreads(2)
    cfg=load(a.polish);assert cfg["engine_commit"]==PIN and cfg["baseline_run"]==50087432719
    root=a.previous;baseline=root/"Remember_This_Song_R4_720p.mp4"
    receipt=load(root/"R4_QC_RECEIPT.json");assert receipt["full_R4_candidate"] and receipt["decoded_ok"] and not receipt["black_freeze_events"]
    assert receipt["sha256"]==cfg["baseline_sha256"]==sha(baseline)
    lineage=load(root/"R4_SHOT_LINEAGE.json")
    assert len(lineage)==42 and sum(x["frames"] for x in lineage)==6145 and sum(x["retained_return_gif"] for x in lineage)==13
    assert [x["shot"] for x in lineage]==[f"S{i:03}" for i in range(1,43)]
    assert all(x["start_frame"]==sum(y["frames"] for y in lineage[:i]) for i,x in enumerate(lineage))
    by={x["shot"]:x for x in lineage}
    assert {x["shot"] for x in lineage if x["provider"]=="Gemini supplied"}==HERO
    a.out.mkdir(parents=True,exist_ok=True)
    hero_dir=a.out/"hero-inputs";hero_dir.mkdir()
    sel=load(root/"R4_SELECTION.json")
    assert a.heroes.stat().st_size==sel["hero_archive"]["size_bytes"] and sha(a.heroes)==sel["hero_archive"]["sha256"]
    with zipfile.ZipFile(a.heroes) as z:
        for sid in HERO:
            name=by[sid]["receipt"]["file"]
            assert Path(name).name==name
            (hero_dir/name).write_bytes(z.read(name))
    cache={}
    def source(sid):
        if sid in cache:return cache[sid]
        r=by[sid];provider=r["provider"]
        if provider=="Gemini supplied":p=hero_dir/r["receipt"]["file"]
        elif provider=="Godot native":
            d=a.native/f"r4-native-{sid}";assert load(d/"NATIVE_SHOT_RECEIPT.json")==r["receipt"]
            p=d/(sid+".mp4")
        else:
            assert provider=="R3 retained"
            d=a.shards/f"rev3-world-{r['receipt']['worker']}"/sid if "worker" in r["receipt"] else None
            if d is None or not (d/(sid+".mp4")).exists():
                candidates=list(a.shards.glob(f"rev3-world-*/{sid}/{sid}.mp4"));assert len(candidates)==1
                d=candidates[0].parent
            assert load(d/"CAMERA_DIRECTION_RECEIPT.json")==r["receipt"]
            p=d/(sid+".mp4")
        assert sha(p)==r["sha256"],sid
        v=next(x for x in probe(p)["streams"] if x["codec_type"]=="video")
        assert (int(v["nb_read_frames"]),v["width"],v["height"],v["avg_frame_rate"])==(r["frames"],W,H,"24/1")
        cache[sid]=p;return p
    oldjoins={r["shot_id"]:r for r in receipt["transitions"]}
    replacements={};ledgers=[];proof=a.out/"join-proofs";proof.mkdir()
    def put(k,f):
        assert k not in replacements,k
        replacements[k]=f
    for j in cfg["joins"]:
        l,r=by[j["from"]],by[j["to"]]
        left,right=source(l["shot"]),source(r["shot"])
        cut=r["start_frame"];pre,post,restore=j["before"],j["after"],j["restore_before"]
        assert cut==l["start_frame"]+l["frames"] and pre+post>=4
        assert pre<=l["frames"] and post<=r["frames"]
        old=oldjoins.get(l["shot"]);assert restore==(old["frames"] if old else 0)
        # A hero's raw source is not blended on its own side of the boundary.
        assert (l["shot"] not in HERO or pre==0) and (r["shot"] not in HERO or post==0)
        n=max(pre,restore,1);ls=read_frames(left,l["frames"]-n,n);rs=read_frames(right,0,max(post,1))
        # Restore any previous baked-in transition not covered by the new transition.
        for i in range(max(restore-pre,0)):
            k=cut-restore+i;put(k,ls[n-restore+i])
        for i in range(pre+post):
            k=cut-pre+i
            if i<pre:
                aa,bb=ls[n-pre+i],rs[0]
            else:aa,bb=ls[-1],rs[i-pre]
            put(k,blend(aa,bb,(i+1)/(pre+post+1),j["style"]))
        start=cut-max(pre,restore);end=cut+post
        sample_indices=sorted(set([start,cut-1,cut,end-1]))
        before=[];after=[]
        for k in sample_indices:
            if k<0 or k>=6145:continue
            f=read_frames(baseline,k,1)[0]
            before.append(cv2.resize(f,(320,180)))
            after.append(cv2.resize(replacements.get(k,f),(320,180)))
        pp=proof/(l["shot"]+"-"+r["shot"]+".jpg")
        assert cv2.imwrite(str(pp),cv2.vconcat([cv2.hconcat(before),cv2.hconcat(after)]))
        ledgers.append({**j,"cut_frame":cut,"modified_window":[start,end],"outgoing_sha256":l["sha256"],"incoming_sha256":r["sha256"],"proof_sha256":sha(pp),"previous_transition":old,"actual_blended_frames":pre+post,"restored_source_frames":max(restore-pre,0)})
    assert len(ledgers)==7 and len(replacements)<200
    # Verify no accidentally selected frames of Gemini footage are blended.
    for j in ledgers:
        if j["from"] in HERO:assert j["before"]==0
        if j["to"] in HERO:assert j["after"]==0
    picture=a.out/"picture.mp4";final=a.out/"Remember_This_Song_Revision5_720p.mp4"
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r","24","-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","16","-threads","4","-pix_fmt","yuv420p",str(picture)]
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    c=cv2.VideoCapture(str(baseline));assert c.isOpened()
    count=changed=0
    try:
        while True:
            ok,f=c.read()
            if not ok:break
            assert f.shape==(H,W,3)
            candidate=replacements.get(count)
            if candidate is not None:
                changed+=int(not np.array_equal(f,candidate));f=candidate
            p.stdin.write(np.ascontiguousarray(f).tobytes());count+=1
    except BaseException:
        p.kill();raise
    finally:
        c.release();p.stdin.close()
    assert p.wait()==0 and count==6145 and changed>0
    run(["ffmpeg","-v","error","-y","-i",str(picture),"-i",str(baseline),"-map","0:v:0","-map","1:a:0","-c","copy","-movflags","+faststart",str(final)]);picture.unlink()
    run(["ffmpeg","-v","error","-xerror","-i",str(final),"-f","null","-"])
    info=probe(final);v=next(x for x in info["streams"] if x["codec_type"]=="video");au=next(x for x in info["streams"] if x["codec_type"]=="audio")
    assert int(v["nb_read_frames"])==6145 and v["avg_frame_rate"]=="24/1"
    audio=audio_digest(final);assert audio==audio_digest(baseline),"Audio AAC packet stream changed"
    delta=abs(float(v["duration"])-float(au["duration"]))*1000;assert delta<50
    qc=run(["ffmpeg","-hide_banner","-i",str(final),"-vf","blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-60dB:d=0.5","-an","-f","null","-"],capture_output=True,text=True)
    events=[x for x in qc.stderr.splitlines() if "black_start:" in x or "freeze_start:" in x or "freeze_end:" in x]
    (a.out/"BLACK_FREEZE_LOG.txt").write_text("\n".join(events)+"\n")
    # Pre-encode exact passthrough outside listed frame windows; delivered picture is newly encoded.
    report={"revision":5,"status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING" if not events else "REVIEW_REQUIRED","baseline_run":50087432719,"baseline_sha256":sha(baseline),"video_sha256":sha(final),"file":final.name,"frames":count,"duration":count/24,"resolution":[W,H],"fps":24,"decoded_ok":True,"audio_aac_stream_identical":True,"audio_aac_sha256":audio,"original_audio_sha256":receipt["audio_sha256"],"av_delta_ms":delta,"shot_count":42,"return_gifs":13,"gemini_source_unchanged":True,"gemini_previous_baked_join_restored":True,"godot_shots":receipt["godot_shots"],"new_join_count":len(ledgers),"frame_window_count":len(replacements),"preencode_changed_frames":changed,"preencode_unmodified_outside_windows":count-len(replacements),"black_freeze_events":events,"new_inference":False,"new_godot_renders":False,"lyric_alignment":receipt["lyric_alignment"],"creative_approval":False,"qualified_for_merge":False,"run_id":int(os.environ["GITHUB_RUN_ID"])}
    dump(a.out/"R5_QC_RECEIPT.json",report);dump(a.out/"R5_TRANSITION_LEDGER.json",ledgers);dump(a.out/"ffprobe.json",info)
    shutil.copy2(a.polish,a.out/"R5_POLISH_PLAN.json");shutil.copy2(root/"R4_SHOT_LINEAGE.json",a.out)
    shutil.rmtree(hero_dir)
    print("R5 FINAL QC",json.dumps(report),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for key in ("engine","previous","shards","native","heroes","polish","out"):p.add_argument("--"+key,type=Path,required=True)
    main(p.parse_args())
