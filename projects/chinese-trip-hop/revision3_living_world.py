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
    prev=load(a.previous/"REVISION2_QC_RECEIPT.json")
    film=a.previous/"Remember_This_Song_Revision2_QC2_720p.mp4"
    assert prev["video_sha256"]==sha(film)=="5b99a189f3e1d4d4717c0e5a0d3264c5ae6a4ba61d0be1ec32973d5860125c13"
    assert prev["freeze_warnings"]==0 and prev["decoded_ok"]
    plan=load(a.previous/"LYRIC_EDIT_PASS_RECEIPT.json")
    beat_path=next(a.beats.rglob("beat-this.json"));beats=load(beat_path)
    assert beats["source_sha256"]==plan["source_sha256"]==prev["audio_sha256"]
    assert beats["engine"]=="beat_this_onnx" and len(beats["beat_positions_seconds"])>300
    assert len(plan["shots"])==42 and sum(s["frames"] for s in plan["shots"])==6145
    for shot in plan["shots"]:
        shot["repair"]=True
        shot["repair_reasons"]=["revision3_internal_world_motion"]
    plan.update(revision=3,previous_run=49999935151,previous_asr_matched_lines=plan["asr_matched_lines"],repair_shots=[x["id"] for x in plan["shots"]],music_motion_basis="measured Beat This! beat and downbeat timestamps, not lyric timestamps")
    a.out.mkdir(parents=True,exist_ok=True)
    dump(a.out/"LYRIC_EDIT_PASS_RECEIPT.json",plan)
    shutil.copy2(a.previous/"CAMERA_DIRECTION_PASS_RECEIPT.json",a.out/"PARENT_CAMERA_RECEIPTS.json")
    shutil.copy2(beat_path,a.out/"beat-this.json")
    for name in ["WHISPER_TRANSCRIPT.json","LYRIC_CANDIDATES_REVIEW_ONLY.srt"]:shutil.copy2(a.previous/name,a.out/name)
    print("REV3 PLAN",len(plan["shots"]),plan["frames"],len(beats["beat_positions_seconds"]),flush=True)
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
    beat=load(a.edit/"beat-this.json")
    bt=np.array(beat["beat_positions_seconds"],np.float32)
    for shot in plan["shots"]:
        if shot["worker"]!=a.worker:continue
        aid=shot["asset_id"];n=shot["num"];sid=shot["id"];N=shot["frames"];f=a.out/sid
        if not shot["repair"]:
            old=a.prior_shard/sid;r=load(old/"CAMERA_DIRECTION_RECEIPT.json")
            assert r==old_receipts[sid] and r["run_id"]==49997111307 and sha(old/(sid+".mp4"))==r["video_sha256"] and r["frames"]==N and r["start_frame"]==shot["start"]
            shutil.copytree(old,f);print("REUSED VERIFIED SHOT",sid,flush=True);continue
        row=by[aid];p=a.source/row["path"];assert sha(p)==row["sha256"]
        df=a.depth/aid;dr=load(df/"receipt.json");dh=sha(df/"depth.png");assert dh==dr["outputs"]["depth.png"] and dr["source_sha256"]==row["sha256"] and dr["run_id"]==49987242147
        mf=a.masks/aid;mr=load(mf/"SEGMENTATION_PASS_RECEIPT.json");mh=sha(mf/"SEGMENTATION_PASS_RECEIPT.json");assert mr["source_sha256"]==row["sha256"] and mr["depth_sha256"]==dh and mr["run_id"]==49992675459
        # Recover only complete, independently verified shot outputs from the failed run.
        previous=a.prior_shard/sid
        if (previous/"CAMERA_DIRECTION_RECEIPT.json").is_file():
            r=load(previous/"CAMERA_DIRECTION_RECEIPT.json")
            assert r["run_id"]==50003172249 and r["revision"]==3 and r["engine_commit"]==PIN
            assert (r["shot"],r["asset_id"],r["source_sha256"],r["depth_sha256"],r["mask_receipt_sha256"],r["frames"],r["start_frame"])==(sid,aid,row["sha256"],dh,mh,N,shot["start"])
            assert r["parent_video_sha256"]==old_receipts[sid]["video_sha256"]
            clip=previous/(sid+".mp4")
            assert sha(clip)==r["video_sha256"] and int(probe(clip)["streams"][0]["nb_read_frames"])==N
            assert sha(previous/"PRE_CAMERA_PROOF.jpg")==r["internal_motion"]["pre_camera_proof_sha256"]
            assert sha(previous/"LIVING_WORLD_FX_LEDGER.json")==r["internal_motion"]["native_fx_ledger_sha256"]
            if shot["return_fx"]:
                g=r["return_gif"];assert g["changed_frames"]>0 and sha(previous/"return-motion.gif")==g["sha256"] and sha(previous/"RETURN_GIF_LEDGER.json")==g["ledger_sha256"]
            shutil.copytree(previous,f);print("REV3 RECOVERED COMPLETE SHOT",sid,flush=True);continue
        f.mkdir()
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
        # Build full-duration source-coordinate animation from actual source/mask/depth.
        # Prior 72-frame proofs remain provenance, not the primary animated layer.
        seed=302+int(sid[1:])
        native=FXExecutor(seed=seed,ledger_path=f/"LIVING_WORLD_FX_LEDGER.json",consumer="revision3_living_world")
        fx_specs=[];world_counts={};phase=shot["occurrence"]*.73
        depth_small=cv2.resize(d,(SW,SH))
        yy,xx=np.mgrid[0:SH,0:SW].astype(np.float32)
        def feather(m,s=3):return np.clip(cv2.GaussianBlur(m.astype(np.float32)/255,(0,0),s),0,1)
        def add(e,label,b,strength,opacity):
            if label not in masks:return
            x0,y0,x1,y1=rect(b,SW,SH)
            mm=feather(mask(label))[y0:y1,x0:x1]*(1-protect[y0:y1,x0:x1])
            if label=="sky":mm*=np.clip((.90-depth_small[y0:y1,x0:x1])/.42,0,1)
            if np.max(mm)<.02:return
            fx_specs.append((e,label,(x0,y0,x1,y1),strength,opacity,mm[...,None]));world_counts[e]=0
        for spec in er.get("effects_selected",[]):
            add(spec["id"],spec["mask"],spec["roi"],min(1.,spec["strength"]*1.5),min(.95,spec["opacity"]*1.6))
        # Scene-specific additions with verified mask coverage.
        for label,e,st,op in [("window","FX2-LIGHT-002",.9,.7),("lamp","FX2-LIGHT-021",.95,.85),("sky","FX2-ATM-021",.6,.55),("fire","FX2-LIGHT-023",.85,.8),("water","FX2-SURFACE-023",.9,.8)]:
            if label in prompts(n) and not any(z[0]==e and z[1]==label for z in fx_specs):add(e,label,prompts(n)[label],st,op)
        # Slow continuous sky advection in distant masked regions; no global picture warp.
        sky_alpha=feather(mask("sky"),4)*(1-protect)*np.clip((.92-depth_small)/.40,0,1)
        char_alpha=feather(char,2);train_alpha=ops.signed_distance_alpha(train,3) if train.any() else None
        train_bg=ops.inpaint_background(base,train) if train.any() else None
        # Authored region anchors from full-source portrait inspection.
        eye_centers={2:[(.466,.214)],9:[(.406,.157)],10:[(.390,.240)],11:[(.315,.240)],13:[(.374,.245)],14:[(.419,.151),(.463,.144)],16:[(.368,.205)],30:[(.421,.244)]}
        eyes=eye_centers.get(n,[])
        subject_geometry=None
        if char.any():
            sy,sx=np.where(char>0);left,right,top,bottom=float(sx.min()),float(sx.max()),float(sy.min()),float(sy.max())
            bh=max(1,bottom-top);bw=max(1,right-left);cy=top+bh*.28;cx=(left+right)/2
            r=np.clip((yy-top)/bh,0,1)
            head=np.exp(-((r-.18)/.25)**2)*char_alpha
            cloth=np.clip((r-.25)/.75,0,1)*char_alpha
            # Spatially varying mesh: face follows coherent head tilt; fabric moves independently.
            subject_geometry=(cx,cy,bh,bw,head,cloth)
        layers={"subject":0,"eye_compression_candidate":0,"train":0,"sky":0,"environment":0,"beat_lighting":0}
        energies=[]
        pre_motion=[];last_pre=[None];proof=[]
        def move_world(k,ease,ctx):
            assert xx.shape==yy.shape==(SH,SW),"Full-frame motion coordinate grid corrupted"
            t=k/FPS;duration=N/FPS;frac=k/max(1,N-1);im=base.copy()
            if np.any(sky_alpha>.02):
                sx=3+16*frac+2*math.sin(t*.55+phase);sy=1.2*math.sin(t*.4+phase)
                adv=cv2.remap(base,xx-sx,yy-sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT101)
                al=sky_alpha[...,None]*.88;new=np.uint8(np.clip(im*(1-al)+adv*al,0,255))
                layers["sky"]+=int(np.mean(cv2.absdiff(new,im))>.01);im=new
            for e,label,(x0,y0,x1,y1),strength,opacity,alpha in fx_specs:
                patch=im[y0:y1,x0:x1];before=patch.copy()
                # Beat envelope modulates practical lights, not camera shake or global flashing.
                pulse=ctx.transient if label in ("fire","lamp","window","water") else 0
                changed=native.apply_frame(e,before,ctx,{"strength":strength,"roi":[0,0,1,1]})
                al=np.clip(alpha*opacity*(.84+.16*pulse),0,1)
                patch[:]=np.uint8(np.clip(before*(1-al)+changed*al,0,255))
                world_counts[e]+=int(np.any(patch!=before))
            layers["environment"]+=int(np.mean(cv2.absdiff(base,im))>.01)
            if train_alpha is not None:
                # Actual segmented train plane translated toward the scene's foreground.
                # Only the newly exposed part of the old train uses the inpainted background.
                direction=-1 if n in (7,10,28) else 1
                scale=1+.12*frac;tx=direction*(2+30*frac);ty=3+10*frac
                fg,al=ops.transform_plane(base,train_alpha,tx,ty,scale);al=np.clip(al,0,1)[...,None]
                back=np.uint8(np.clip(im*(1-train_alpha[...,None])+train_bg*train_alpha[...,None],0,255))
                new=np.uint8(np.clip(fg*al+back*(1-al),0,255))
                # Avoid changing the foreground traveler where the projected train overlaps.
                new=np.uint8(np.clip(new*(1-char_alpha[...,None])+im*char_alpha[...,None],0,255))
                layers["train"]+=int(np.mean(cv2.absdiff(new,im))>.01);im=new
            if subject_geometry is not None:
                cx,cy,bh,bw,head,cloth=subject_geometry
                breath=math.sin(2*math.pi*t/3.3+phase);gust=math.sin(2*math.pi*t/2.2+phase)+.42*math.sin(t*6+phase)
                tilt=.008*math.sin(t*1.1+phase)
                dx=head*(2.3*math.sin(t*.83+phase)-tilt*(yy-cy))+cloth*(4.6*gust+1.3*np.sin(yy*.07+t*3))
                dy=head*(1.5*breath+tilt*(xx-cx))+cloth*(1.6*breath)
                moved=cv2.remap(im,xx-dx,yy-dy,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REFLECT101)
                layers["subject"]+=int(np.mean(cv2.absdiff(moved,im))>.005);im=moved
                # Tiny localized eyelid compression is an authored candidate, not verified facial animation.
                blink=max(0,1-abs((t+phase)%4.2-2.1)/.13)**1.4
                if blink>.01 and eyes:
                    mx=xx.copy();my=yy.copy();actual=False
                    for ex,ey in eyes:
                        ex*=SW;ey*=SH
                        if char[int(ey),int(ex)]==0:continue
                        m=np.exp(-(((xx-ex)/12)**2+((yy-ey)/5)**2))*char_alpha
                        my+=(yy-ey)*blink*m*1.5;actual=True
                    if actual:
                        blinked=cv2.remap(im,mx,my,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REFLECT101)
                        layers["eye_compression_candidate"]+=int(np.any(blinked!=im));im=blinked
            return im.astype(np.float32)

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
                fximg=fx.apply_frame(effect,clip,ctx,{"roi":[0,0,1,1],"strength":1.0})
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
            gif_yy,gif_xx=np.mgrid[0:y1-y0,0:x1-x0].astype(np.float32);edge=np.minimum(np.minimum(gif_xx,x1-x0-1-gif_xx),np.minimum(gif_yy,y1-y0-1-gif_yy))
            ga=(cv2.GaussianBlur(mm,(0,0),2)*np.clip(edge/14,0,1)*(1-protect[y0:y1,x0:x1])*.95)[...,None]
            gifrec={"effect":effect,"boundary":boundary,"roi":roi,"sha256":sha(gp),"unique_frames":unique,"decoded_frames":len(gif),"ledger_sha256":sha(f/"RETURN_GIF_LEDGER.json")}
        camera_name=shot["camera"]
        # (start x, end x, start y, end y, zoom start, zoom end) in output pixels.
        curves={"quiet_hold":(0,2,0,0,1.014,1.018),"subject_push":(-4,7,1,-3,1.018,1.065),"wide_reveal":(14,-14,-2,3,1.04,1.025),"lateral_left":(20,-20,0,-3,1.045,1.045),"lateral_right":(-20,20,0,3,1.045,1.045),"slow_pull":(3,-7,-3,0,1.08,1.018),"detail_reveal":(-10,8,4,-5,1.11,1.045),"low_track":(-16,14,6,4,1.055,1.07),"window_reveal":(-14,19,0,-2,1.075,1.045),"train_follow":(-18,18,1,-2,1.045,1.065),"sunrise_release":(5,-8,6,-7,1.075,1.018)}
        # Keep motion inside the composition; camera is secondary.
        if camera_name=="quiet_hold":curves[camera_name]=(-7,8,0,-2,1.025,1.035)
        if shot["occurrence"]>1 and camera_name=="train_follow":curves[camera_name]=(18,-14,-3,4,1.075,1.045)
        x0c,x1c,y0c,y1c,z0,z1=curves[camera_name]
        motion_deltas={"character":0,"train":0,"environment":0,"return_gif":0}
        def gen():
            for k in range(N):
                p=k/max(1,N-1);ease=.72*p+.28*p*p*(3-2*p);t=k/FPS
                absolute=(shot["start"]+k)/FPS
                j=np.searchsorted(bt,absolute);nearest=min(abs(absolute-float(bt[min(j,len(bt)-1)])),abs(absolute-float(bt[max(0,j-1)])))
                pulse=float(math.exp(-nearest/.095))
                ctx=FXContext(t=t,duration=N/FPS,frame_index=k,fps=FPS,energy=.45+.35*pulse,transient=pulse)
                im=move_world(k,ease,ctx)
                if gif is not None:
                    patch=im[y0:y1,x0:x1];delta=(gif[(k//2)%len(gif)]-gif[0])*ga
                    patch+=delta;motion_deltas["return_gif"]+=int(np.max(np.abs(delta))>1)
                im=np.uint8(np.clip(im,0,255))
                # Independent pre-camera motion measurement, measured adjacent frames.
                small=cv2.resize(im,(240,135),interpolation=cv2.INTER_AREA)
                if last_pre[0] is not None:pre_motion.append(float(np.mean(cv2.absdiff(small,last_pre[0]))))
                last_pre[0]=small
                if k in (0,N//2,N-1):proof.append(cv2.resize(im,(320,180)))
                image=cv2.resize(im,(W,H),interpolation=cv2.INTER_CUBIC)
                yield ops.warp_depth(image,d,x0c+(x1c-x0c)*ease,y0c+(y1c-y0c)*ease,z0+(z1-z0)*ease)
        target=f/(sid+".mp4");encode(target,gen(),N)
        if gifrec:gifrec["changed_frames"]=motion_deltas["return_gif"];assert motion_deltas["return_gif"]>0,"return GIF produced no changed pixels"
        motion_deltas.update(character=layers["subject"],train=layers["train"],environment=layers["environment"])
        save(f/"PRE_CAMERA_PROOF.jpg",cv2.hconcat(proof))
        assert pre_motion and max(pre_motion)>0.001,"No verified internal motion"
        assert (f/"LIVING_WORLD_FX_LEDGER.json").is_file(),"No native FX execution evidence"
        receipt={"status":"TECHNICAL_CANDIDATE_VISUAL_REVIEW_PENDING","shot":sid,"asset_id":aid,"source_sha256":row["sha256"],"depth_sha256":dh,"mask_receipt_sha256":mh,"engine_commit":PIN,"run_id":int(os.environ["GITHUB_RUN_ID"]),"frames":N,"start_frame":shot["start"],"camera":camera_name,"curve":curves[camera_name],"depth_consumed":True,"camera_implementation":"native warp_depth","motion_input_sha256":{"environment":er["output_sha256"],"character":cr.get("output_sha256"),"train":trec.get("output_sha256")},"motion_changed_frames":motion_deltas,"return_gif":gifrec,"video_sha256":sha(target),"human_visual_approval":False}
        receipt.update(revision=3,repair_reasons=shot["repair_reasons"],parent_run=49999935151,parent_video_sha256=old_receipts[sid]["video_sha256"],internal_motion={"layers":layers,"fx_changed_frames":world_counts,"mean_adjacent_pixel_delta":float(np.mean(pre_motion)),"max_adjacent_pixel_delta":float(max(pre_motion)),"pre_camera_proof_sha256":sha(f/"PRE_CAMERA_PROOF.jpg"),"native_fx_ledger_sha256":sha(f/"LIVING_WORLD_FX_LEDGER.json"),"subject_method":"mask-weighted articulated head and cloth displacement; eyelid compression candidates only","train_method":"native inpaint and independent mask-plane transform; no verified wheel rotation","music_basis":"measured beat timestamps modulate local FX","visual_review":"pending"})
        dump(f/"CAMERA_DIRECTION_RECEIPT.json",receipt);print("REV3 WORLD MOTION",sid,camera_name,N,motion_deltas,flush=True)
def finish(a):
    boot_engine(a)
    from render.film_transitions import transition_plan,render_picture
    from general.reusable.tools.export_variety_qc import analyze,compare_reports
    a.out.mkdir(parents=True,exist_ok=True)
    plan=load(a.edit/"LYRIC_EDIT_PASS_RECEIPT.json");total=plan["frames"];clips=[];receipts=[]
    old_receipts={r["shot"]:r for r in load(a.edit/"PARENT_CAMERA_RECEIPTS.json")["receipts"]}
    for s in plan["shots"]:
        sid=s["id"];f=a.shards/f"rev3-world-{s['worker']}"/sid;r=load(f/"CAMERA_DIRECTION_RECEIPT.json");p=f/(sid+".mp4")
        assert r["shot"]==sid and r["frames"]==s["frames"] and r["start_frame"]==s["start"] and r["engine_commit"]==PIN and r["run_id"] in (50003172249,int(os.environ["GITHUB_RUN_ID"])) and sha(p)==r["video_sha256"]
        assert r["revision"]==3 and r["parent_video_sha256"]==old_receipts[sid]["video_sha256"]
        assert sha(f/"PRE_CAMERA_PROOF.jpg")==r["internal_motion"]["pre_camera_proof_sha256"] and sha(f/"LIVING_WORLD_FX_LEDGER.json")==r["internal_motion"]["native_fx_ledger_sha256"]
        if s["return_fx"]:
            g=r["return_gif"];assert g["changed_frames"]>0 and sha(f/"return-motion.gif")==g["sha256"] and sha(f/"RETURN_GIF_LEDGER.json")==g["ledger_sha256"]
        clips.append((sid,p,s["frames"]));receipts.append(r)
    assert len(clips)==42 and sum(n for _,_,n in clips)==total
    joins=transition_plan([{"id":"FX2-TRANS-032","joins":[{"shot_id":sid,"frames":16} for sid in ["S005","S009","S016","S024","S030"]]},{"id":"FX2-TRANS-031","joins":[{"shot_id":sid,"frames":20} for sid in ["S012","S022","S032","S039"]]}],[(sid,n) for sid,p,n in clips])
    pic=a.out/"picture.mp4";trans=render_picture(clips,joins,width=W,height=H,fps=FPS,output=pic,seed=302,ledger=a.out/"TRANSITION_EXECUTION_LEDGER.json")
    assert int(probe(pic)["streams"][0]["nb_read_frames"])==total
    inv=load(a.source/"SOURCE_INVENTORY.json");audio=a.source/inv["audio"]["path"];assert sha(audio)==plan["source_sha256"]
    final=a.out/"Remember_This_Song_Revision3_720p.mp4";target=total*2000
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
    vb=analyze(bf,5,.992,3,a.out/"REV1_VARIETY.jpg");va=analyze(final,5,.992,3,a.out/"REV3_VARIETY.jpg")
    dump(a.out/"VARIETY_COMPARISON.json",compare_reports(vb,va))
    pv=a.previous/"Remember_This_Song_Revision2_QC2_720p.mp4";assert sha(pv)=="5b99a189f3e1d4d4717c0e5a0d3264c5ae6a4ba61d0be1ec32973d5860125c13"
    vprev=analyze(pv,5,.992,3,a.out/"REV2_BASELINE_VARIETY.jpg");dump(a.out/"REV3_VARIETY_COMPARISON.json",compare_reports(vprev,va))
    qc={"status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING" if not events and corr>.99 else "REVIEW_REQUIRED","video_sha256":sha(final),"frames":total,"duration":total/FPS,"audio_sha256":sha(audio),"audio_video_delta_ms":abs(float(v["duration"])-float(au["duration"]))*1000,"audio_waveform_correlation":corr,"black_freeze_events":events,"decoded_ok":True,"shot_count":42,"unique_source_assets":29,"return_gif_count":sum(r["return_gif"] is not None for r in receipts),"transitions":trans,"asr_matched_lines":plan["asr_matched_lines"],"lyric_lines":plan["total_lyric_lines"],"lyric_status":"candidate alignment only; human review pending","mask_artifact_review":"pending","wan_consumed":False,"creative_approval":False,"production_complete":False}
    qc.update(revision=3,parent_run=49999935151,prior_freeze_warnings=0,internal_motion_shots=sum(r["internal_motion"]["max_adjacent_pixel_delta"]>.001 for r in receipts),subject_motion_shots=sum(r["internal_motion"]["layers"]["subject"]>0 for r in receipts),train_motion_shots=sum(r["internal_motion"]["layers"]["train"]>0 for r in receipts),eye_compression_candidate_shots=sum(r["internal_motion"]["layers"]["eye_compression_candidate"]>0 for r in receipts),freeze_warnings=sum("freeze_start:" in e for e in events),repaired_shots=[r["shot"] for r in receipts if r["run_id"]==int(os.environ["GITHUB_RUN_ID"])],reused_shots=sum(r["run_id"]==50003172249 for r in receipts),prior_lyric_matches=plan["previous_asr_matched_lines"],forced_language=plan["forced_language"],original_image_order_preserved=True,qualified_for_merge=False)
    shutil.copy2(a.edit/"LYRIC_CANDIDATES_REVIEW_ONLY.srt",a.out)
    dump(a.out/"REVISION3_QC_RECEIPT.json",qc);dump(a.out/"CAMERA_DIRECTION_PASS_RECEIPT.json",{"status":"TECHNICAL_CANDIDATES_VISUAL_REVIEW_PENDING","receipts":receipts});dump(a.out/"ffprobe.json",meta);shutil.copy2(a.edit/"LYRIC_EDIT_PASS_RECEIPT.json",a.out);shutil.copy2(a.edit/"WHISPER_TRANSCRIPT.json",a.out)
    print("REV3 FINAL QC",json.dumps({k:v for k,v in qc.items() if k!="transitions"}),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["edit","camera","finish"])
    for x in ["engine","source","baseline","out","order","lyrics","depth","masks","motion","edit","shards","previous","prior-shard","beats"]:p.add_argument("--"+x,type=Path)
    p.add_argument("--worker",type=int);a=p.parse_args();{"edit":edit,"camera":camera,"finish":finish}[a.mode](a)
