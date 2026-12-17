#!/usr/bin/env python3
"""Selective full-stack finishing pass. Preserve R5, never silently promote candidate output."""
import argparse, hashlib, json, os, subprocess, shutil, sys
from pathlib import Path
import cv2,numpy as np
from revision2_depth import boot_engine,load,dump,sha,PIN
from revision5_polish import probe,audio_digest,read_frames,blend
W,H,FPS=1280,720,24
R5="63b57e9a9ca1da9630f222b167c108b3629e0dde29fd4b1011e44e63a49ae890"
HERO={"S018","S032"}
def run(cmd,**kw):return subprocess.run(cmd,check=True,**kw)
def baseline(a):
    p=a.previous/"Remember_This_Song_Revision5_720p.mp4"
    r=load(a.previous/"R5_QC_RECEIPT.json")
    assert sha(p)==r["video_sha256"]==R5 and r["decoded_ok"] and not r["black_freeze_events"]
    rows=load(a.previous/"R4_SHOT_LINEAGE.json")
    assert len(rows)==42 and [s["shot"] for s in rows]==[f"S{i:03}" for i in range(1,43)]
    assert sum(s["frames"] for s in rows)==6145
    assert all(s["start_frame"]==sum(x["frames"] for x in rows[:i]) for i,s in enumerate(rows))
    assert {s["shot"] for s in rows if s["provider"]=="Gemini supplied"}==HERO
    assert sum(s["retained_return_gif"] for s in rows)==13
    return p,r,{s["shot"]:s for s in rows}
def artifact(a,name):
    d=a.candidates/name
    if not d.is_dir():
        assert (a.candidates/"PASS_RECEIPT.json").is_file()
        d=a.candidates
    summary=load(d/"PASS_RECEIPT.json")
    assert summary["run_id"]==50127341250 and summary["master_sha256"]==R5 and summary["engine_commit"]==PIN
    return d,summary
def inspect_candidate(a,name,sid,expected,n,passed=True):
    d,s=artifact(a,name);f=d/sid;r=load(f/"RECEIPT.json");p=f/(sid+".mp4")
    assert r["shot"]==sid and r["frames"]==n and r in s["candidate_receipts"]
    assert sha(p)==r["video_sha256"]==expected and r["decoded_ok"]
    assert bool(r["technical_pass"])==passed
    v=probe(p)["streams"];assert len(v)==1 and v[0]["codec_type"]=="video"
    assert (int(v[0]["nb_read_frames"]),v[0]["width"],v[0]["height"],v[0]["avg_frame_rate"])==(n,W,H,"24/1")
    return p,r,f
def decoder(p,n,start=0):
    c=cv2.VideoCapture(str(p));assert c.isOpened()
    if start:
        c.set(cv2.CAP_PROP_POS_FRAMES,start);assert abs(c.get(cv2.CAP_PROP_POS_FRAMES)-start)<.5
    try:
        for i in range(n):
            ok,f=c.read();assert ok and f.shape==(H,W,3),(p,start+i)
            yield f
    finally:c.release()
def encode(p,frames,n):
    proc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r","24","-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","16","-threads","4","-pix_fmt","yuv420p",str(p)],stdin=subprocess.PIPE)
    count=0
    try:
        for f in frames:
            assert f.shape==(H,W,3);proc.stdin.write(np.ascontiguousarray(f).tobytes());count+=1
    except BaseException:proc.kill();raise
    finally:proc.stdin.close()
    assert proc.wait()==0 and count==n
def events(p):
    run(["ffmpeg","-v","error","-xerror","-i",str(p),"-f","null","-"])
    r=run(["ffmpeg","-hide_banner","-i",str(p),"-vf","blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-60dB:d=0.5","-an","-f","null","-"],capture_output=True,text=True)
    return [x for x in r.stderr.splitlines() if "black_start:" in x or "freeze_start:" in x or "freeze_end:" in x]
def repair(a,config):
    p,r,by=baseline(a);s=by["S030"];n=s["frames"];job=config["repair"]
    clip,prior,f=inspect_candidate(a,job["artifact"],"S030",job["source_sha256"],n,False)
    assert prior["events"] and prior["gif_sha256"]==sha(f/"return-animation.gif")
    assert sha(f/"FX_LEDGER.json")==prior["fx_ledger_sha256"]
    a.out.mkdir(parents=True,exist_ok=True);final=a.out/"S030_repaired.mp4"
    # Move the already-generated GIF treatment throughout its actual shot length.
    # No pseudo-depth or second model inference; fixed-speed cinematic camera.
    def frames():
        for i,im in enumerate(decoder(clip,n)):
            q=i/max(1,n-1)
            mat=cv2.getRotationMatrix2D((W/2,H/2),0,1.045+.065*q)
            mat[0,2]+=(-17+34*q);mat[1,2]+=-3+6*q
            yield cv2.warpAffine(im,mat,(W,H),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REFLECT101)
    encode(final,frames(),n)
    assert int(probe(final)["streams"][0]["nb_read_frames"])==n
    ev=events(final);samples=[n//5,n//2,n-2]
    top=[cv2.resize(read_frames(clip,i,1)[0],(320,180)) for i in samples]
    bottom=[cv2.resize(read_frames(final,i,1)[0],(320,180)) for i in samples]
    assert cv2.imwrite(str(a.out/"S030_BEFORE_AFTER.jpg"),cv2.vconcat([cv2.hconcat(top),cv2.hconcat(bottom)]))
    shutil.copy2(f/"return-animation.gif",a.out/"return-animation.gif")
    rec={"shot":"S030","status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING" if not ev else "REVIEW_REQUIRED","technical_pass":not ev,"frames":n,"source_candidate_sha256":sha(clip),"video_sha256":sha(final),"gif_sha256":sha(a.out/"return-animation.gif"),"prior_events":prior["events"],"events":ev,"parent_run":50127341250,"run_id":int(os.environ["GITHUB_RUN_ID"]),"master_preserved":True,"consumed_in_film":False,"new_inference":False}
    dump(a.out/"S030_REPAIR_RECEIPT.json",rec);print("S030 REPAIR QC",json.dumps(rec),flush=True)
    if ev:raise RuntimeError("S030 candidate still needs review; original R5 remains intact")
def assemble(a,config):
    p,r,by=baseline(a);a.out.mkdir(parents=True,exist_ok=True)
    assert config["engine_commit"]==PIN and config["master_sha256"]==R5 and config["candidate_run"]==50127341250
    old_joins=load(a.previous/"R5_TRANSITION_LEDGER.json")
    protected=set()
    for j in old_joins:protected.update(range(*j["modified_window"]))
    for sid in HERO:protected.update(range(by[sid]["start_frame"],by[sid]["start_frame"]+by[sid]["frames"]))
    selected={};reports=[]
    for v in config["selected"]:
        sid=v["shot"];s=by[sid];assert sid not in HERO and sid not in selected
        c,rec,f=inspect_candidate(a,v["artifact"],sid,v["sha256"],s["frames"])
        if sid in {"S001","S016"}:
            godot=load(f/"GODOT_CONSUMPTION.json")
            assert rec["native_graphical"] and sha(f/"GODOT_CONSUMPTION.json")==rec["godot_consumption_sha256"]
            assert godot["rendering_method"]=="gl_compatibility"
            assert godot["plane_count"]==3 if sid=="S001" else godot["path_object"]
        if sid=="S027":
            assert s["retained_return_gif"] and rec["gif_sha256"]==sha(f/"return-animation.gif")
            assert rec["fx_ledger_sha256"]==sha(f/"FX_LEDGER.json")
            assert all(rec["engine_execution_counts"][k]>0 for k in ("painterly","fx_v2","generative_parallax","reactive_controls"))
        if v["mode"]=="grade":assert rec["audio_aac_sha256"]==r["audio_aac_sha256"] and not rec["audio_processing"]
        selected[sid]=(v,c,rec);reports.append({**v,"receipt":rec,"start_frame":s["start_frame"],"frames":s["frames"],"consumed_frames":0,"preencode_changed_frames":0})
    assert set(selected)=={"S001","S016","S027","S035","S042"}
    target={x["shot"]:x for x in reports}
    # S016 is outside the seven R5 join windows. Rebuild its existing outgoing 16-frame
    # transition with the same R5 gentle luminance blend implementation instead of a morph.
    cut=by["S017"]["start_frame"];incoming=read_frames(p,cut,1)[0]
    assert by["S016"]["start_frame"]+by["S016"]["frames"]==cut
    assert not set(range(cut-16,cut))&protected
    picture=a.out/"picture.mp4";final=a.out/"Remember_This_Song_R5_FullStack_720p.mp4"
    base_iter=decoder(p,6145)
    changed=0;unchanged_protected=0;global_index=0;joinframes=0
    def frames():
        nonlocal changed,unchanged_protected,global_index,joinframes
        for sid,s in by.items():
            candidate=None
            if sid in selected:
                spec,clip,rec=selected[sid];candidate=decoder(clip,s["frames"])
            for i in range(s["frames"]):
                f=next(base_iter);g=next(candidate) if candidate is not None else None
                assert global_index==s["start_frame"]+i
                result=f
                if candidate is not None and global_index not in protected and i>=spec.get("preserve_head_frames",0):
                    result=g
                    if spec["mode"]=="replace_train_join" and i>=s["frames"]-16:
                        result=blend(g,incoming,(i-s["frames"]+17)/16,"steam_luminance")
                        joinframes+=1
                    target[sid]["consumed_frames"]+=1
                    d=int(not np.array_equal(f,result))
                    target[sid]["preencode_changed_frames"]+=d;changed+=d
                if global_index in protected:
                    assert np.array_equal(f,result);unchanged_protected+=1
                global_index+=1
                yield result
            if candidate is not None:
                try:next(candidate);raise AssertionError("Unexpected extra frames")
                except StopIteration:pass
    encode(picture,frames(),6145)
    assert global_index==6145 and unchanged_protected==len(protected) and joinframes==16
    assert all(v["consumed_frames"]>0 and v["preencode_changed_frames"]>0 for v in reports)
    run(["ffmpeg","-v","error","-y","-i",str(picture),"-i",str(p),"-map","0:v:0","-map","1:a:0","-c","copy","-movflags","+faststart",str(final)]);picture.unlink()
    info=probe(final);v=next(x for x in info["streams"] if x["codec_type"]=="video");au=next(x for x in info["streams"] if x["codec_type"]=="audio")
    assert (int(v["nb_read_frames"]),v["width"],v["height"],v["avg_frame_rate"])==(6145,W,H,"24/1")
    ah=audio_digest(final);assert ah==audio_digest(p)==r["audio_aac_sha256"]
    delta=abs(float(v["duration"])-float(au["duration"]))*1000;assert delta<50
    ev=events(final);(a.out/"BLACK_FREEZE_LOG.txt").write_text("\n".join(ev)+"\n")
    proof=a.out/"comparison";proof.mkdir()
    for sid in selected:
        s=by[sid];ks=[s["start_frame"]+x for x in (s["frames"]//4,s["frames"]//2,3*s["frames"]//4)]
        top=[cv2.resize(read_frames(p,k,1)[0],(320,180)) for k in ks]
        bottom=[cv2.resize(read_frames(final,k,1)[0],(320,180)) for k in ks]
        assert cv2.imwrite(str(proof/(sid+".jpg")),cv2.vconcat([cv2.hconcat(top),cv2.hconcat(bottom)]))
    ks=[cut-16,cut-9,cut-1,cut];top=[cv2.resize(read_frames(p,k,1)[0],(320,180)) for k in ks];bottom=[cv2.resize(read_frames(final,k,1)[0],(320,180)) for k in ks]
    assert cv2.imwrite(str(proof/"S016-S017_join.jpg"),cv2.vconcat([cv2.hconcat(top),cv2.hconcat(bottom)]))
    report={"revision":5,"edition":"fullstack_final_candidate","status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING" if not ev else "REVIEW_REQUIRED","master_run":50124146912,"parent_fullstack_run":50127341250,"video_sha256":sha(final),"file":final.name,"frames":6145,"duration":6145/24,"resolution":[W,H],"fps":24,"decoded_ok":True,"shot_count":42,"return_gifs":13,"fresh_return_gifs":["S027"],"retained_return_gifs":12,"selected_shots":sorted(selected),"new_godot_shots":["S001","S016"],"fresh_engines_consumed":["Godot","FX V2","Painterly Motion","Generative Engine"],"new_train_join_frames":joinframes,"seven_R5_joins_preserved_preencode":True,"gemini_frames_unchanged_preencode":True,"preencode_protected_frames":unchanged_protected,"preencode_changed_frames":changed,"audio_aac_stream_identical":True,"audio_aac_sha256":ah,"av_delta_ms":delta,"black_freeze_events":ev,"S030_original_retained":True,"lyric_alignment":r["lyric_alignment"],"new_model_inference":False,"creative_approval":False,"qualified_for_merge":False,"run_id":int(os.environ["GITHUB_RUN_ID"])}
    dump(a.out/"R5_FULLSTACK_QC_RECEIPT.json",report);dump(a.out/"R5_FULLSTACK_LINEAGE.json",reports);dump(a.out/"ffprobe.json",info)
    shutil.copy2(a.selection,a.out/"R5_FULLSTACK_SELECTION.json");shutil.copy2(a.previous/"R5_TRANSITION_LEDGER.json",a.out);shutil.copy2(a.previous/"R4_SHOT_LINEAGE.json",a.out)
    print("R5 FULLSTACK FINAL QC",json.dumps(report),flush=True)
    if ev:raise RuntimeError("Final candidate has detected visual QC events; R5 baseline remains available")
if __name__=="__main__":
    q=argparse.ArgumentParser();q.add_argument("mode",choices=["repair","assemble"])
    for key in ("engine","previous","candidates","selection","out"):q.add_argument("--"+key,type=Path,required=True)
    a=q.parse_args();boot_engine(a);cv2.setNumThreads(2);cfg=load(a.selection)
    {"repair":repair,"assemble":assemble}[a.mode](a,cfg)
