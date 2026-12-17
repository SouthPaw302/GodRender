#!/usr/bin/env python3
"""Rev2: integrate verified native passes; preserve recurring compositions as living motifs."""
import argparse, collections, difflib, hashlib, json, math, os, re, shutil, subprocess, sys, wave
from pathlib import Path
from importlib import import_module
import cv2,numpy as np
from PIL import Image,ImageSequence
from revision2_depth import rows,sha,load,dump,save,boot_engine
from revision2_passes import prompts,rect
PIN="514ae9945498abca7c295a589694444abda76939"
W,H,FPS=1280,720,24
SW,SH=960,540
BASE="0dd043fbc24e4960615dbf89095c4821ee1d952aa40a9df3fbcbe1cb544f518c"
# The director's return-motif treatments: canonical FX IDs, region class, camera move.
RETURNS={
"S023":("FX2-LIGHT-002","window","lateral_left"),
"S024":("FX2-LIGHT-021","lamp","detail_reveal"),
"S025":("FX2-ATM-001","sky","slow_pull"),
"S026":("FX2-LIGHT-027","sky","lateral_right"),
"S027":("FX2-ATM-002","sky","low_track"),
"S028":("FX2-LIGHT-002","window","window_reveal"),
"S029":("FX2-MOTION-002","sky","lateral_left"),
"S030":("FX2-LIGHT-002","window","slow_pull"),
"S031":("FX2-ATM-001","sky","train_follow"),
"S039":("FX2-MOTION-002","sky","lateral_right"),
"S040":("FX2-LIGHT-027","sky","train_follow"),
"S041":("FX2-MOTION-022","vegetation","detail_reveal"),
"S042":("FX2-LIGHT-025","sky","sunrise_release"),
}
WIDE={15,18,20,21,23,26,32};HOLD={5,8,12,16,27,29,31};TRAIN={7,10,26,28}
def run(*a):subprocess.run(a,check=True)
def probe(p):return json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-show_format","-of","json",str(p)]))
def pcm(p):return subprocess.check_output(["ffmpeg","-v","error","-xerror","-i",str(p),"-map","0:a:0","-ar","48000","-ac","2","-f","s16le","-"])
def norm(s,c):return "".join(x for x in c.convert(s) if "\u3400"<=x<="\u9fff")
def edit(a):
    boot_engine(a)
    from general.reusable.tools.specialist_contract import provider,require_opt_in
    from faster_whisper import WhisperModel
    from huggingface_hub import snapshot_download
    from opencc import OpenCC
    a.out.mkdir(parents=True,exist_ok=True)
    inv=load(a.source/"SOURCE_INVENTORY.json");audio=a.source/inv["audio"]["path"];assert sha(audio)==inv["audio"]["sha256"]
    baseline=load(a.baseline/"FULL_WORKPRINT_RECEIPT.json");di=load(a.baseline/"direction.json")
    assert baseline["sha256"]==BASE and sha(a.baseline/baseline["file"])==BASE
    raw=pcm(audio);assert len(raw)%4==0
    samples=len(raw)//4;duration=samples/48000;total=round(duration*FPS);assert total==6145
    require_opt_in(load(a.order),"whisper-cpu");cfg=provider("whisper-cpu")
    weights=Path(snapshot_download(cfg["model"],revision=cfg["revision"],token=False,allow_patterns=list(cfg["components"])))
    assert {k:sha(weights/k) for k in cfg["components"]}==cfg["components"]
    model=WhisperModel(str(weights),device="cpu",compute_type="int8",cpu_threads=4,num_workers=1,local_files_only=True)
    language="yue" if "yue" in model.supported_languages else "zh"
    segments=[];chunks=[]
    for i,core_start in enumerate(range(0,samples,52*48000)):
        core_end=min(samples,core_start+52*48000);start=max(0,core_start-6*48000);end=min(samples,core_end+6*48000);p=a.out/f"chunk-{i}.wav"
        with wave.open(str(p),"wb") as f:f.setnchannels(2);f.setsampwidth(2);f.setframerate(48000);f.writeframes(raw[start*4:end*4])
        chunk={"start":start/48000,"end":end/48000,"sha256":sha(p)}
        try:
            gen,info=model.transcribe(str(p),language=language,task="transcribe",beam_size=5,word_timestamps=True,vad_filter=False,condition_on_previous_text=False,temperature=0.0)
            nseg=0
            for seg in gen:
                offset=start/48000;lo=core_start/48000;hi=core_end/48000
                words=[{"text":w.word,"start":w.start+offset,"end":w.end+offset,"probability":float(w.probability)} for w in seg.words or [] if lo<=(w.start+w.end)/2+offset<hi and w.end>=w.start and float(w.probability)>=.15]
                if not words:continue
                segments.append({"text":"".join(w["text"] for w in words),"start":words[0]["start"],"end":words[-1]["end"],"words":words,"avg_logprob":seg.avg_logprob,"no_speech_prob":seg.no_speech_prob});nseg+=1
            chunk.update(status="transcribed",language=info.language,forced_language=language,segments=nseg,core_start=core_start/48000,core_end=core_end/48000)
        except Exception as exc:chunk.update(status="review_required",error=str(exc)[:400])
        chunks.append(chunk);p.unlink()
    segments.sort(key=lambda r:r["start"])
    dump(a.out/"WHISPER_TRANSCRIPT.json",{"forced_language":language,"model":cfg["model"],"revision":cfg["revision"],"components":cfg["components"],"source_sha256":sha(audio),"chunks":chunks,"segments":segments})
    c=OpenCC("t2s");lines=[];section=""
    for line in a.lyrics.read_text().splitlines():
        line=line.strip()
        if not line or line.startswith("#"):continue
        if line.startswith("["):section=line.strip("[]");continue
        if norm(line,c):lines.append({"section":section,"text":line,"normalized":norm(line,c)})
    obs=[];ts=[]
    for seg in segments:
        for word in seg["words"] or [{"text":seg["text"],"start":seg["start"],"end":seg["end"]}]:
            q=norm(word["text"],c)
            for i,x in enumerate(q):
                obs.append(x);ts.append((word["start"]+(word["end"]-word["start"])*i/len(q),word["start"]+(word["end"]-word["start"])*(i+1)/len(q)))
    mapping={}
    for b in difflib.SequenceMatcher(None,"".join(x["normalized"] for x in lines),"".join(obs),autojunk=False).get_matching_blocks():
        for j in range(b.size):mapping[b.a+j]=b.b+j
    start=0;aligned=[]
    for line in lines:
        n=len(line["normalized"]);found=[mapping[i] for i in range(start,start+n) if i in mapping];start+=n
        ratio=len(found)/n;t0=ts[min(found)][0] if found else None;t1=ts[max(found)][1] if found else None
        good=ratio>=.7 and len(found)>=4 and t0 is not None and 0<t1-t0<=max(10,n*.8) and max(found)-min(found)+1<=n*2
        aligned.append({**line,"matched_fraction":ratio,"start":t0 if good else None,"end":t1 if good else None,"status":"ASR_MATCH_CANDIDATE" if good else "UNVERIFIED"})
    previous=load(a.previous/"LYRIC_EDIT_PASS_RECEIPT.json")
    pq=load(a.previous/"REVISION2_QC_RECEIPT.json")
    assert pq["video_sha256"]=="deb6789bd412f23f7a5ff5c7915c018757f5d6afbf8f847bb7bb500f757f0df1"
    assert previous["source_sha256"]==sha(audio) and previous["frames"]==total
    parent=load(a.previous/"CAMERA_DIRECTION_PASS_RECEIPT.json");assert len(parent["receipts"])==42
    dump(a.out/"PARENT_CAMERA_RECEIPTS.json",parent)
    for i,line in enumerate(aligned):
        old=previous["lyric_lines"][i];assert old["text"]==line["text"]
        if old["start"] is not None and (line["start"] is None or (old["matched_fraction"]>line["matched_fraction"] and abs(old["start"]-line["start"])<=2)):
            aligned[i]={**old,"evidence":"prior multilingual ASR"}
        elif line["start"] is not None:line["evidence"]="forced "+language+" ASR"
    last=-1
    for line in aligned:
        if line["start"] is not None:
            if line["start"]<last-.15:line.update(start=None,end=None,status="UNVERIFIED_CONFLICT")
            else:last=line["end"]
    counts=collections.Counter();shots=[];cursor=0
    actual={x["shot"]:x["retained_frames"] for x in baseline["timing_recovery"]["late_shot_adjustments"]}
    indices={int(r["id"].split("-")[1]):i for i,r in enumerate(rows(a.source))}
    for old,n in zip(baseline["native_shots"],di["asset_sequence"]):
        sid=old["shot"];length=actual.get(sid,old["frames"]);counts[n]+=1
        move=RETURNS[sid][2] if sid in RETURNS else "train_follow" if n in TRAIN else "quiet_hold" if n in HOLD else "wide_reveal" if n in WIDE else "subject_push"
        shots.append({"id":sid,"asset_id":f"art-{n:02}","num":n,"worker":indices[n]%8,"start":cursor,"frames":length,"occurrence":counts[n],"camera":move,"return_fx":list(RETURNS[sid][:2]) if sid in RETURNS else None})
        cursor+=length
    assert cursor==total and len(shots)==42 and len([s for s in shots if s["occurrence"]>1])==13
    # Preserve every image placement. Move nearby cuts toward strong matched vocal starts only,
    # never synthesize timings, and leave unverified lyrics explicitly unresolved.
    shots=[dict(x) for x in previous["shots"]]
    anchors=sorted(round(x["start"]*FPS) for x in aligned if x["start"] is not None)
    adjustments=[]
    for i in range(3,len(shots)):
        old=shots[i]["start"];near=[t for t in anchors if abs(t-old)<=9 and t-shots[i-1]["start"]>=60 and shots[i]["start"]+shots[i]["frames"]-t>=60]
        if near:
            new=min(near,key=lambda t:abs(t-old));d=new-old
            shots[i-1]["frames"]+=d;shots[i]["start"]=new;shots[i]["frames"]-=d
            if d:adjustments.append({"shot":shots[i]["id"],"old":old,"new":new,"reason":"nearby ASR lyric start candidate"})
    assert sum(s["frames"] for s in shots)==total
    for s in shots:s["lyric_candidates"]=[i for i,l in enumerate(aligned) if l["start"] is not None and s["start"]/FPS<=l["start"]<(s["start"]+s["frames"])/FPS]
    old_by={x["id"]:x for x in previous["shots"]}
    freeze={"S002","S005","S007","S008","S010","S012","S013","S021"}
    events=pq["black_freeze_events"]
    starts=[float(e.split("freeze_start:")[1]) for e in events if "freeze_start:" in e]
    ends=[float(e.split("freeze_end:")[1]) for e in events if "freeze_end:" in e]
    for lo,hi in zip(starts,ends):
        for row in previous["shots"]:
            if row["start"]/FPS<hi and (row["start"]+row["frames"])/FPS>lo:freeze.add(row["id"])
    for sh in shots:
        old=old_by[sh["id"]]
        sh["repair_reasons"]=(["freeze_interval"] if sh["id"] in freeze else [])+(["lyric_cut_adjustment"] if (sh["start"],sh["frames"])!=(old["start"],old["frames"]) else [])
        sh["repair"]=bool(sh["repair_reasons"])
    out={"status":"EDIT_PLAN_ASR_CANDIDATES_REVIEW_PENDING","runtime_commit":PIN,"source_sha256":sha(audio),"source_decoded_samples":samples,"decoded_duration":duration,"frames":total,"shots":shots,"lyric_lines":aligned,"asr_matched_lines":sum(x["start"] is not None for x in aligned),"total_lyric_lines":len(aligned),"cut_adjustments":adjustments,"original_order_preserved":True,"return_placements":13,"wan_disposition":"Both 256px candidates visually rejected for severe image corruption; not consumed.","human_lyric_approval":False}
    out.update(previous_run=49997111307,previous_asr_matched_lines=previous["asr_matched_lines"],forced_language=language,repair_shots=[r["id"] for r in shots if r["repair"]],freeze_shots=sorted(freeze))
    def stamp(t):
        ms=round(t*1000);return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
    cues=["{}\n{} --> {}\n{}\n".format(i+1,stamp(l["start"]),stamp(l["end"]),l["text"]) for i,l in enumerate([v for v in aligned if v["start"] is not None])]
    (a.out/"LYRIC_CANDIDATES_REVIEW_ONLY.srt").write_text("\n".join(cues),encoding="utf-8")
    dump(a.out/"LYRIC_EDIT_PASS_RECEIPT.json",out);print("REV2 QC EDIT",total,len(shots),out["asr_matched_lines"],len(aligned),out["repair_shots"],flush=True)
def clip_frames(folder,label,src,depth_hash,mask_receipt_hash):
    r=load(folder/(label.upper()+"_PASS_RECEIPT.json"));assert r["source_sha256"]==src and r["depth_sha256"]==depth_hash and r["mask_receipt_sha256"]==mask_receipt_hash and r["runtime_commit"]==PIN and r["run_id"]==49992675459
    if "output_sha256" not in r:return [],r
    p=folder/(label+".mp4");assert sha(p)==r["output_sha256"]
    cap=cv2.VideoCapture(str(p));frames=[]
    while True:
        ok,f=cap.read()
        if not ok:break
        frames.append(f)
    cap.release();assert len(frames)==r["frames"]==72 and frames[0].shape==(SH,SW,3)
    return frames,r
def encode(p,frames,n):
    proc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(p)],stdin=subprocess.PIPE)
    count=0
    try:
        for f in frames:proc.stdin.write(np.ascontiguousarray(f).tobytes());count+=1
    finally:proc.stdin.close()
    assert proc.wait()==0 and count==n and int(probe(p)["streams"][0]["nb_read_frames"])==n
def camera(a):
    boot_engine(a)
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    ops=import_module("general.reusable.depth-parallax-25d.depth_parallax_25d")
    plan=load(a.edit/"LYRIC_EDIT_PASS_RECEIPT.json")
    a.out.mkdir(parents=True,exist_ok=True);by={r["id"]:r for r in rows(a.source)}
    old_receipts={r["shot"]:r for r in load(a.edit/"PARENT_CAMERA_RECEIPTS.json")["receipts"]}
    for shot in plan["shots"]:
        if shot["worker"]!=a.worker:continue
        aid=shot["asset_id"];n=shot["num"];sid=shot["id"];N=shot["frames"];f=a.out/sid
        if not shot["repair"]:
            old=a.prior_shard/sid;r=load(old/"CAMERA_DIRECTION_RECEIPT.json")
            assert r==old_receipts[sid] and r["run_id"]==49997111307 and sha(old/(sid+".mp4"))==r["video_sha256"] and r["frames"]==N and r["start_frame"]==shot["start"]
            shutil.copytree(old,f);print("REUSED VERIFIED SHOT",sid,flush=True);continue
        f.mkdir()
        row=by[aid];p=a.source/row["path"];assert sha(p)==row["sha256"]
        df=a.depth/aid;dr=load(df/"receipt.json");dh=sha(df/"depth.png");assert dh==dr["outputs"]["depth.png"] and dr["source_sha256"]==row["sha256"] and dr["run_id"]==49987242147
        mf=a.masks/aid;mr=load(mf/"SEGMENTATION_PASS_RECEIPT.json");mh=sha(mf/"SEGMENTATION_PASS_RECEIPT.json");assert mr["source_sha256"]==row["sha256"] and mr["depth_sha256"]==dh and mr["run_id"]==49992675459
        original=cv2.imread(str(p));depth=cv2.imread(str(df/"depth.png"),-1)
        def crop(im):
            if n==19:
                hh,ww=im.shape[:2];cw=round(hh*16/9);x=(ww-cw)//2;return im[:,x:x+cw]
            return im
        base=cv2.resize(crop(original),(SW,SH));d=cv2.resize(crop(depth),(W,H)).astype(np.float32)/65535
        masks={}
        for name,m in mr["masks"].items():
            mp=mf/(name+".png");assert sha(mp)==m["sha256"]
            masks[name]=cv2.resize(crop(cv2.imread(str(mp),0)),(SW,SH),interpolation=cv2.INTER_NEAREST)
        def mask(name):return masks.get(name,np.zeros((SH,SW),np.uint8))
        char=mask("character");train=mask("train")
        protect=cv2.dilate(np.maximum(char,train),np.ones((9,9),np.uint8)).astype(np.float32)/255
        cs,cr=clip_frames(a.motion/aid,"character_animation",row["sha256"],dh,mh);tr,trec=clip_frames(a.motion/aid,"train_animation",row["sha256"],dh,mh);en,er=clip_frames(a.motion/aid,"environmental_fx",row["sha256"],dh,mh)
        assert en,"missing environment proof"
        # Reuse actual rendered motion clip pixels, not merely the effect names.
        def smooth_mask(m,k=9):return cv2.GaussianBlur(cv2.dilate(m,np.ones((k,k),np.uint8)),(0,0),3).astype(np.float32)[...,None]/255
        ca=smooth_mask(char,5);ta=smooth_mask(train,55)
        # Existing environmental result is the base. Independent native layers are composited in source coordinates.
        effect=None;gif=None;gifrec=None;changed=0
        if shot["return_fx"]:
            effect,label=shot["return_fx"];roi=prompts(n).get(label,[.45,.03,.98,.46]);x0,y0,x1,y1=rect(roi,SW,SH)
            clip=base[y0:y1,x0:x1].copy();assert clip.size
            # Real source-relative GIF: animate a canonical FX over the region, decode, then use deltas.
            fx=FXExecutor(seed=302+int(sid[1:]),ledger_path=f/"RETURN_GIF_LEDGER.json",consumer="revision2_recurring_motif")
            seq=[]
            for j in range(36):
                t=j/12;ctx=FXContext(t=t,duration=3,frame_index=j,fps=12,energy=.55,transient=.15)
                fximg=fx.apply_frame(effect,clip,ctx,{"roi":[0,0,1,1],"strength":.80})
                k=math.sin(math.pi*j/35)**.65
                seq.append(Image.fromarray(cv2.cvtColor(np.uint8(np.clip(clip.astype(np.float32)*(1-k)+fximg*k,0,255)),cv2.COLOR_BGR2RGB)))
            gp=f/"return-motion.gif";seq[0].save(gp,save_all=True,append_images=seq[1:],duration=83,loop=0,optimize=False)
            with Image.open(gp) as im:gif=[cv2.cvtColor(np.array(fr.convert("RGB")),cv2.COLOR_RGB2BGR).astype(np.float32) for fr in ImageSequence.Iterator(im)]
            unique=len({hashlib.sha256(x.tobytes()).hexdigest() for x in gif});assert unique>2
            mm=mask(label)[y0:y1,x0:x1].astype(np.float32)/255
            if mm.max()==0:
                # A rejected semantic mask must not be silently replaced with an inferred one.
                # An explicitly authored rectangle is a different, recorded candidate boundary.
                mm=np.ones_like(mm);boundary="authored ROI; SAM candidate absent"
            else:boundary="SAM2 candidate mask"
            yy,xx=np.mgrid[0:y1-y0,0:x1-x0].astype(np.float32);edge=np.minimum(np.minimum(xx,x1-x0-1-xx),np.minimum(yy,y1-y0-1-yy))
            ga=(cv2.GaussianBlur(mm,(0,0),2)*np.clip(edge/14,0,1)*(1-protect[y0:y1,x0:x1])*.8)[...,None]
            gifrec={"effect":effect,"boundary":boundary,"roi":roi,"sha256":sha(gp),"unique_frames":unique,"decoded_frames":len(gif),"ledger_sha256":sha(f/"RETURN_GIF_LEDGER.json")}
        camera_name=shot["camera"]
        # (start x, end x, start y, end y, zoom start, zoom end) in output pixels.
        curves={"quiet_hold":(0,2,0,0,1.014,1.018),"subject_push":(-4,7,1,-3,1.018,1.065),"wide_reveal":(14,-14,-2,3,1.04,1.025),"lateral_left":(20,-20,0,-3,1.045,1.045),"lateral_right":(-20,20,0,3,1.045,1.045),"slow_pull":(3,-7,-3,0,1.08,1.018),"detail_reveal":(-10,8,4,-5,1.11,1.045),"low_track":(-16,14,6,4,1.055,1.07),"window_reveal":(-14,19,0,-2,1.075,1.045),"train_follow":(-18,18,1,-2,1.045,1.065),"sunrise_release":(5,-8,6,-7,1.075,1.018)}
        if "freeze_interval" in shot["repair_reasons"]:
            camera_name="sustained_depth_drift"
            sign=1 if int(sid[1:])%2 else -1
            curves[camera_name]=(-25*sign,25*sign,4,-5,1.065,1.095)
        x0c,x1c,y0c,y1c,z0,z1=curves[camera_name]
        motion_deltas={"character":0,"train":0,"environment":0,"return_gif":0}
        def idx(k):q=k%142;return min(q,142-q)
        def gen():
            for k in range(N):
                p=k/max(1,N-1);ease=.75*p+.25*p*p*(3-2*p) if "freeze_interval" in shot["repair_reasons"] else p*p*(3-2*p);i=idx(k+shot["occurrence"]*7)
                im=en[i].astype(np.float32);motion_deltas["environment"]+=int(np.mean(cv2.absdiff(en[i],base))>.01)
                if cs:
                    delta=cs[i].astype(np.float32)-base.astype(np.float32);im+=delta*ca*.80;motion_deltas["character"]+=int(np.max(np.abs(delta*ca))>1)
                if tr:
                    j=round(71*ease);delta=tr[j].astype(np.float32)-base.astype(np.float32);im+=delta*ta*.85;motion_deltas["train"]+=int(np.max(np.abs(delta*ta))>1)
                if gif is not None:
                    patch=im[y0:y1,x0:x1];delta=(gif[(k//2)%len(gif)]-gif[0])*ga;patch+=delta;motion_deltas["return_gif"]+=int(np.max(np.abs(delta))>1)
                image=cv2.resize(np.uint8(np.clip(im,0,255)),(W,H),interpolation=cv2.INTER_CUBIC)
                yield ops.warp_depth(image,d,x0c+(x1c-x0c)*ease,y0c+(y1c-y0c)*ease,z0+(z1-z0)*ease)
        target=f/(sid+".mp4");encode(target,gen(),N)
        if gifrec:gifrec["changed_frames"]=motion_deltas["return_gif"];assert motion_deltas["return_gif"]>0,"return GIF produced no changed pixels"
        receipt={"status":"TECHNICAL_CANDIDATE_VISUAL_REVIEW_PENDING","shot":sid,"asset_id":aid,"source_sha256":row["sha256"],"depth_sha256":dh,"mask_receipt_sha256":mh,"engine_commit":PIN,"run_id":int(os.environ["GITHUB_RUN_ID"]),"frames":N,"start_frame":shot["start"],"camera":camera_name,"curve":curves[camera_name],"depth_consumed":True,"camera_implementation":"native warp_depth","motion_input_sha256":{"environment":er["output_sha256"],"character":cr.get("output_sha256"),"train":trec.get("output_sha256")},"motion_changed_frames":motion_deltas,"return_gif":gifrec,"video_sha256":sha(target),"human_visual_approval":False}
        receipt.update(repair_reasons=shot["repair_reasons"],parent_run=49997111307,parent_video_sha256=old_receipts[sid]["video_sha256"])
        dump(f/"CAMERA_DIRECTION_RECEIPT.json",receipt);print("REV2 CAMERA REPAIR",sid,camera_name,N,motion_deltas,flush=True)
def finish(a):
    boot_engine(a)
    from render.film_transitions import transition_plan,render_picture
    from general.reusable.tools.export_variety_qc import analyze,compare_reports
    a.out.mkdir(parents=True,exist_ok=True)
    plan=load(a.edit/"LYRIC_EDIT_PASS_RECEIPT.json");total=plan["frames"];clips=[];receipts=[]
    old_receipts={r["shot"]:r for r in load(a.edit/"PARENT_CAMERA_RECEIPTS.json")["receipts"]}
    for s in plan["shots"]:
        sid=s["id"];f=a.shards/f"rev2-qc2-camera-{s['worker']}"/sid;r=load(f/"CAMERA_DIRECTION_RECEIPT.json");p=f/(sid+".mp4")
        assert r["shot"]==sid and r["frames"]==s["frames"] and r["start_frame"]==s["start"] and r["engine_commit"]==PIN and r["run_id"]==(int(os.environ["GITHUB_RUN_ID"]) if s["repair"] else 49997111307) and sha(p)==r["video_sha256"]
        if not s["repair"]:assert r==old_receipts[sid]
        if s["return_fx"]:
            g=r["return_gif"];assert g["changed_frames"]>0 and sha(f/"return-motion.gif")==g["sha256"] and sha(f/"RETURN_GIF_LEDGER.json")==g["ledger_sha256"]
        clips.append((sid,p,s["frames"]));receipts.append(r)
    assert len(clips)==42 and sum(n for _,_,n in clips)==total
    joins=transition_plan([{"id":"FX2-TRANS-032","joins":[{"shot_id":sid,"frames":16} for sid in ["S005","S009","S016","S024","S030"]]},{"id":"FX2-TRANS-031","joins":[{"shot_id":sid,"frames":20} for sid in ["S012","S022","S032","S039"]]}],[(sid,n) for sid,p,n in clips])
    pic=a.out/"picture.mp4";trans=render_picture(clips,joins,width=W,height=H,fps=FPS,output=pic,seed=302,ledger=a.out/"TRANSITION_EXECUTION_LEDGER.json")
    assert int(probe(pic)["streams"][0]["nb_read_frames"])==total
    inv=load(a.source/"SOURCE_INVENTORY.json");audio=a.source/inv["audio"]["path"];assert sha(audio)==plan["source_sha256"]
    final=a.out/"Remember_This_Song_Revision2_QC2_720p.mp4";target=total*2000
    run("ffmpeg","-v","error","-y","-i",str(pic),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-af",f"apad=whole_len={target},atrim=end_sample={target}","-ar","48000","-c:a","aac","-b:a","320k","-movflags","+faststart",str(final));pic.unlink()
    run("ffmpeg","-v","error","-xerror","-i",str(final),"-f","null","-")
    meta=probe(final);v=next(x for x in meta["streams"] if x["codec_type"]=="video");au=next(x for x in meta["streams"] if x["codec_type"]=="audio")
    assert int(v["nb_read_frames"])==total and abs(float(au["duration"])-total/FPS)<.05
    # Full-frame black/freeze detection and original soundtrack correlation.
    proc=subprocess.run(["ffmpeg","-hide_banner","-i",str(final),"-vf","blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-60dB:d=0.5","-an","-f","null","-"],capture_output=True,text=True,check=True)
    events=[x for x in proc.stderr.splitlines() if "black_start:" in x or "freeze_start:" in x or "freeze_end:" in x]
    (a.out/"BLACK_FREEZE_LOG.txt").write_text("\n".join(events)+"\n")
    x=np.frombuffer(pcm(audio),dtype=np.int16).astype(np.float32);y=np.frombuffer(pcm(final),dtype=np.int16).astype(np.float32);m=min(len(x),len(y));corr=float(np.corrcoef(x[:m],y[:m])[0,1])
    before=load(a.baseline/"FULL_WORKPRINT_RECEIPT.json");bf=a.baseline/before["file"];assert sha(bf)==BASE
    vb=analyze(bf,5,.992,3,a.out/"REV1_VARIETY.jpg");va=analyze(final,5,.992,3,a.out/"REV2_VARIETY.jpg")
    dump(a.out/"VARIETY_COMPARISON.json",compare_reports(vb,va))
    pv=a.previous/"Remember_This_Song_Revision2_720p.mp4";assert sha(pv)=="deb6789bd412f23f7a5ff5c7915c018757f5d6afbf8f847bb7bb500f757f0df1"
    vprev=analyze(pv,5,.992,3,a.out/"REV2_BEFORE_QC_VARIETY.jpg");dump(a.out/"QC2_VARIETY_COMPARISON.json",compare_reports(vprev,va))
    qc={"status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING" if not events and corr>.99 else "REVIEW_REQUIRED","video_sha256":sha(final),"frames":total,"duration":total/FPS,"audio_sha256":sha(audio),"audio_video_delta_ms":abs(float(v["duration"])-float(au["duration"]))*1000,"audio_waveform_correlation":corr,"black_freeze_events":events,"decoded_ok":True,"shot_count":42,"unique_source_assets":29,"return_gif_count":sum(r["return_gif"] is not None for r in receipts),"transitions":trans,"asr_matched_lines":plan["asr_matched_lines"],"lyric_lines":plan["total_lyric_lines"],"lyric_status":"candidate alignment only; human review pending","mask_artifact_review":"pending","wan_consumed":False,"creative_approval":False,"production_complete":False}
    qc.update(parent_run=49997111307,prior_freeze_warnings=12,freeze_warnings=sum("freeze_start:" in e for e in events),repaired_shots=plan["repair_shots"],reused_shots=42-len(plan["repair_shots"]),prior_lyric_matches=plan["previous_asr_matched_lines"],forced_language=plan["forced_language"],original_image_order_preserved=True,qualified_for_merge=False)
    shutil.copy2(a.edit/"LYRIC_CANDIDATES_REVIEW_ONLY.srt",a.out)
    dump(a.out/"REVISION2_QC_RECEIPT.json",qc);dump(a.out/"CAMERA_DIRECTION_PASS_RECEIPT.json",{"status":"TECHNICAL_CANDIDATES_VISUAL_REVIEW_PENDING","receipts":receipts});dump(a.out/"ffprobe.json",meta);shutil.copy2(a.edit/"LYRIC_EDIT_PASS_RECEIPT.json",a.out);shutil.copy2(a.edit/"WHISPER_TRANSCRIPT.json",a.out)
    print("REV2 FINAL QC",json.dumps({k:v for k,v in qc.items() if k!="transitions"}),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["edit","camera","finish"])
    for x in ["engine","source","baseline","out","order","lyrics","depth","masks","motion","edit","shards","previous","prior-shard"]:p.add_argument("--"+x,type=Path)
    p.add_argument("--worker",type=int);a=p.parse_args();{"edit":edit,"camera":camera,"finish":finish}[a.mode](a)
