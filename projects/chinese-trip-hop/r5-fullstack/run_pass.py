#!/usr/bin/env python3
"""Fresh, project-bound full-stack candidates, not a new master or synthetic test."""
import argparse, hashlib, json, math, os, shutil, subprocess, sys
from pathlib import Path
from importlib import import_module
import cv2,numpy as np
from PIL import Image,ImageSequence
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from revision2_depth import rows,sha,load,dump,save,boot_engine,PIN
W,H,FPS=1280,720,24
SW,SH=960,540
HERO={"S018","S032"}
R5="63b57e9a9ca1da9630f222b167c108b3629e0dde29fd4b1011e44e63a49ae890"
RETURNS={"S023":("window","FX2-LIGHT-002"),"S024":("lamp","FX2-LIGHT-001"),"S025":("sky","FX2-ATM-001"),"S026":("sky","FX2-LIGHT-002"),"S027":("sky","FX2-ATM-002"),"S028":("window","FX2-LIGHT-002"),"S029":("sky","FX2-MOTION-002"),"S030":("window","FX2-LIGHT-001"),"S031":("sky","FX2-ATM-001"),"S039":("sky","FX2-MOTION-002"),"S040":("sky","FX2-LIGHT-002"),"S041":("vegetation","FX2-MOTION-002"),"S042":("sky","FX2-LIGHT-002")}
def run(cmd,**kw):return subprocess.run(cmd,check=True,**kw)
def probe(p):return json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(p)]))
def decode(p,start,n):
    c=cv2.VideoCapture(str(p));assert c.isOpened()
    c.set(cv2.CAP_PROP_POS_FRAMES,start);assert abs(c.get(cv2.CAP_PROP_POS_FRAMES)-start)<.5
    try:
        for _ in range(n):
            ok,f=c.read();assert ok and f.shape==(H,W,3)
            yield f
    finally:c.release()
def base(a):
    p=a.previous/"Remember_This_Song_Revision5_720p.mp4"
    r=load(a.previous/"R5_QC_RECEIPT.json");assert sha(p)==r["video_sha256"]==R5 and r["decoded_ok"] and r["frames"]==6145 and not r["black_freeze_events"]
    return p,r
def prep(a):
    p,r=base(a);out=a.out;out.mkdir(parents=True,exist_ok=True)
    lineage=load(a.previous/"R4_SHOT_LINEAGE.json")
    assert len(lineage)==42 and sum(x["frames"] for x in lineage)==6145 and sum(x["retained_return_gif"] for x in lineage)==13
    assert {x["shot"] for x in lineage if x["provider"]=="Gemini supplied"}==HERO
    # Native generative-engine bus derived once from the actual retained soundtrack.
    bus=import_module("general.reusable.generative-engine.audio.reactive_core")
    wav=out/"audio.wav"
    run(["ffmpeg","-v","error","-y","-i",str(p),"-map","0:a:0","-ar","48000","-ac","1","-c:a","pcm_s16le",str(wav)])
    samples,sr=bus.load_audio(wav);frames=bus.compute_reactive(samples,sr,24,.78)
    assert len(frames)>=6144
    bus.save_reactive_json(frames,out/"controls.json",24,sr,R5)
    wav.unlink();dump(out/"LINEAGE.json",lineage);dump(out/"BASELINE.json",r)
    for x in lineage:
        n=x["start_frame"]+x["frames"]//2
        im=next(decode(p,n,1));save(out/(x["shot"]+".jpg"),cv2.resize(im,(640,360)))
    dump(out/"PREP_RECEIPT.json",{"baseline_sha256":R5,"audio_aac_sha256":r["audio_aac_sha256"],"control_frames":len(frames),"controls_sha256":sha(out/"controls.json"),"lineage_sha256":sha(out/"LINEAGE.json"),"engine_commit":PIN})
    print("FULLSTACK PREP",len(frames),flush=True)
def context(a):
    r=load(a.inputs/"PREP_RECEIPT.json");assert r["baseline_sha256"]==R5 and r["engine_commit"]==PIN
    assert sha(a.inputs/"controls.json")==r["controls_sha256"] and sha(a.inputs/"LINEAGE.json")==r["lineage_sha256"]
    return {s["shot"]:s for s in load(a.inputs/"LINEAGE.json")},load(a.inputs/"controls.json")["frames"]
def inputs(a,s,wh=(SW,SH)):
    row=next(x for x in rows(a.source) if x["id"]==s["asset"]);aid=row["id"]
    source=a.source/row["path"];assert sha(source)==row["sha256"]
    d=next(a.depth.glob("*/"+aid+"/depth.png"));dr=load(d.parent/"receipt.json")
    assert dr["run_id"]==49987242147 and dr["source_sha256"]==row["sha256"] and sha(d)==dr["outputs"]["depth.png"]
    m=next(a.masks.glob("*/"+aid+"/SEGMENTATION_PASS_RECEIPT.json"));mr=load(m)
    assert mr["run_id"]==49992675459 and mr["source_sha256"]==row["sha256"] and mr["depth_sha256"]==sha(d)
    im=cv2.imread(str(source));dep=cv2.imread(str(d),-1);assert dep.dtype==np.uint16 and dep.shape==im.shape[:2]
    # art-19 retains the exact source crop from earlier passes.
    crop=dr.get("rev1_crop",{}).get("box")
    def trim(x):
        if crop:
            x0,y0,x1,y1=crop;return x[y0:y1,x0:x1]
        return x
    im=cv2.resize(trim(im),wh,interpolation=cv2.INTER_AREA)
    dep=cv2.resize(trim(dep),wh).astype(np.float32)/65535
    masks={}
    for name,rec in mr["masks"].items():
        f=m.parent/(name+".png");assert sha(f)==rec["sha256"]
        masks[name]=cv2.resize(trim(cv2.imread(str(f),0)),wh,interpolation=cv2.INTER_NEAREST)
    return im,dep,masks,{"asset":aid,"source_sha256":row["sha256"],"depth_sha256":sha(d),"mask_receipt_sha256":sha(m),"source_crop":crop,"model_inference_reused":True}
def soft(m,sigma=3):return cv2.GaussianBlur(m,(0,0),sigma).astype(np.float32)/255.0
def masked(a,b,m,amount=1.0):
    k=np.clip(m*amount,0,1)[:,:,None];return np.uint8(np.clip(a.astype(np.float32)*(1-k)+b.astype(np.float32)*k+.5,0,255))
def encode(path,frames,n):
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r","24","-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(path)]
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE);count=0
    try:
        for f in frames:
            if f.shape!=(H,W,3):f=cv2.resize(f,(W,H),interpolation=cv2.INTER_CUBIC)
            p.stdin.write(np.ascontiguousarray(f).tobytes());count+=1
    except BaseException:p.kill();raise
    finally:p.stdin.close()
    assert p.wait()==0 and count==n
def verify(path,n,folder,reference):
    v=probe(path)["streams"][0];assert (int(v["nb_read_frames"]),v["width"],v["height"],v["avg_frame_rate"])==(n,W,H,"24/1")
    last=None;motion=[];samples=[]
    for i,f in enumerate(decode(path,0,n)):
        sm=cv2.resize(f,(320,180))
        if last is not None:motion.append(float(np.mean(cv2.absdiff(sm,last))))
        if i in (0,n//2,n-1):samples.append(sm)
        last=sm
    assert len(samples)==3 and max(motion)>.001
    q=run(["ffmpeg","-hide_banner","-i",str(path),"-vf","blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-60dB:d=0.5","-an","-f","null","-"],capture_output=True,text=True)
    events=[l for l in q.stderr.splitlines() if "black_start:" in l or "freeze_start:" in l or "freeze_end:" in l]
    ref=cv2.resize(reference,(320,180));save(folder/"proof.jpg",cv2.hconcat([ref]+samples))
    return {"video_sha256":sha(path),"frames":n,"mean_adjacent_pixel_delta":float(np.mean(motion)),"events":events,"proof_sha256":sha(folder/"proof.jpg"),"decoded_ok":True,"technical_pass":not events}
def godot(a,s,mode,folder):
    ops=import_module("general.reusable.depth-parallax-25d.depth_parallax_25d")
    im,d,m,ev=inputs(a,s,(W,H));folder.mkdir()
    stage=folder/"scene";stage.mkdir()
    proj=(a.engine/"worlds/illustration-stage/godot/project.godot").read_text().replace("res://stage.tscn","res://world.tscn")
    (stage/"project.godot").write_text(proj)
    for f in ("world.gd","world.tscn"):shutil.copy2(Path(__file__).parent/f,stage/f)
    textures={}
    def add(role,img):
        p=stage/(role+".png");save(p,img);textures[role]={"path":str(p.resolve()),"sha256":sha(p)}
    def rgba(img,alpha):return np.dstack((img,np.uint8(np.clip(alpha,0,1)*255)))
    cfg={"frames":s["frames"],"mode":mode,"textures":textures}
    if mode=="depth":
        # A conservative three-plane separation from measured relative depth.
        # Limit inpainting to narrow edge strips, not reconstruction of hidden scenery.
        q1,q2=np.percentile(d,[36,73]);assert q2>q1
        near=np.uint8(d>=q2)*255;mid=np.uint8((d>=q1)&(d<q2))*255
        near_a=ops.signed_distance_alpha(near,4);mid_a=ops.signed_distance_alpha(mid,4)
        # Remove only boundary strips so slight shifts do not expose doubled edge contours.
        edge=cv2.morphologyEx(near|mid,cv2.MORPH_GRADIENT,np.ones((13,13),np.uint8))
        add("far",cv2.inpaint(im,edge,4,cv2.INPAINT_TELEA))
        add("middle",rgba(im,mid_a));add("near",rgba(im,near_a))
        ev["depth_thresholds"]=[float(q1),float(q2)];ev["layer_travel_px"]=[2,8,17];ev["depth_is_relative_not_metric"]=True
    elif mode=="rig":
        assert "character" in m
        subject=m["character"];yy,xx=np.where(subject>0);assert len(xx)>1000
        # Lower scarf/coat only; preserve all face pixels above this authored joint.
        pivot=[float(np.median(xx)),float(np.quantile(yy,.56))]
        mask=subject.copy();mask[:int(pivot[1]+25)]=0
        assert np.count_nonzero(mask)>1000
        alpha=ops.signed_distance_alpha(mask,5)
        add("background",ops.inpaint_background(im,mask));add("cloth",rgba(im,alpha));cfg["pivot"]=pivot
        ev["rig_scope"]="two Bone2D hierarchy with cloth sprite attachment; not weighted skeletal mesh or full walking animation";ev["pivot_px"]=pivot
    else:
        tm=m["train"];assert np.count_nonzero(tm)>100
        yy,xx=np.where(tm>0);x0=max(0,int(xx.min())-6);x1=min(W,int(xx.max())+7);y0=max(0,int(yy.min())-6);y1=min(H,int(yy.max())+7)
        add("background",ops.inpaint_background(im,tm));add("train",rgba(im,ops.signed_distance_alpha(tm,3))[y0:y1,x0:x1])
        ch=m.get("character",np.zeros((H,W),np.uint8));add("occluder",rgba(im,soft(ch,2)))
        # Local headlight sprite based on the brightest train pixels, not an invented new headlamp.
        crop=im[y0:y1,x0:x1];hh,ww=crop.shape[:2];gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
        heat=np.uint8((gray>np.percentile(gray,97))&(tm[y0:y1,x0:x1]>0))*255
        glow=cv2.GaussianBlur(heat,(0,0),7).astype(np.float32)/255
        tint=np.zeros_like(crop);tint[:]=(90,178,245);add("headlight",rgba(tint,glow*.8))
        yy0,xx0=np.mgrid[0:hh,0:ww];sm=np.exp(-((xx0-ww*.28)**2/max(1,(ww*.33)**2)+(yy0-hh*.17)**2/max(1,(hh*.24)**2)))
        tint[:]=(130,145,156);add("steam",rgba(tint,sm*.32))
        cfg.update(center=[(x0+x1)/2,(y0+y1)/2],travel=[46,19])
        ev["path_direction"]="approach down-right along depicted rail perspective; candidate review required";ev["path_travel_px"]=cfg["travel"];ev["wheel_rotation_claimed"]=False
    config=folder/"SCENE_CONFIG.json";dump(config,cfg);receipt=folder/"GODOT_CONSUMPTION.json";avi=stage/"native.avi"
    env={**os.environ,"LIBGL_ALWAYS_SOFTWARE":"1","GODRENDER_SCENE_CONFIG":str(config.resolve()),"GODRENDER_SCENE_RECEIPT":str(receipt.resolve())}
    with (folder/"godot.log").open("w") as log:
        run(["godot","--headless","--path",str(stage),"--editor","--import","--quit"],stdout=log,stderr=subprocess.STDOUT,timeout=90,env=env)
        run(["xvfb-run","-a","-s","-screen 0 1920x1080x24","godot","--rendering-method","gl_compatibility","--path",str(stage),"--write-movie",str(avi.resolve()),"--fixed-fps","24","--quit-after",str(s["frames"]),"res://world.tscn"],stdout=log,stderr=subprocess.STDOUT,timeout=900,env=env)
    c=load(receipt);assert c["loaded_textures"]=={k:v["sha256"] for k,v in textures.items()} and c["mode"]==mode and c["rendering_method"]=="gl_compatibility"
    assert c["plane_count"]==3 if mode=="depth" else c["bone_count"]==2 if mode=="rig" else c["path_object"]
    final=folder/(s["shot"]+".mp4")
    run(["ffmpeg","-v","error","-xerror","-y","-i",str(avi),"-map","0:v:0","-an","-c:v","libx264","-preset","veryfast","-crf","18","-pix_fmt","yuv420p",str(final)])
    avi.unlink();shutil.rmtree(stage/".godot",ignore_errors=True)
    ev.update(verify(final,s["frames"],folder,cv2.imread(str(a.inputs/(s["shot"]+".jpg")))),native_graphical=True,godot_consumption_sha256=sha(receipt),renderer=c["renderer"],plane_count=c["plane_count"],bone_count=c["bone_count"],path_object=c["path_object"])
    return ev
def environment(a,s,controls,folder,return_mode=False):
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    painter=import_module("general.reusable.painterly-motion.hybrid_painterly_fx")
    gen=import_module("general.reusable.generative-engine.spatial.living_parallax")
    im,d,m,ev=inputs(a,s);folder.mkdir()
    h,w=im.shape[:2];zero=np.zeros((h,w),np.uint8);protect=1-soft(m.get("character",zero),3)
    n=s["frames"];start=s["start_frame"];sid=s["shot"]
    fx=FXExecutor(seed=302+int(sid[1:]),ledger_path=folder/"FX_LEDGER.json",consumer="r5_fullstack_"+sid)
    def ctrl(i):return controls[min(len(controls)-1,start+i)]
    def context(i):
        v=ctrl(i)
        return FXContext(t=i/24,duration=n/24,frame_index=start+i,fps=24,energy=float(v["rms_n"]),transient=float(v["onset_n"]))
    if return_mode:role,eid=RETURNS[sid]
    else:role,eid={"S004":("fire","FX2-FIRE-001"),"S015":("sky","FX2-ATM-002"),"S035":("sky","FX2-ATM-001")}[sid]
    if role in m:mask=soft(m[role],4)*protect;mask_source="verified SAM2 candidate"
    else:
        # Explicit bounded authored region, not mislabeled segmentation.
        roi={"sky":(0,0,1,.48),"window":(.45,.04,.95,.64),"lamp":(.10,.10,.42,.55),"vegetation":(0,.60,.42,1),"fire":(0,.20,.26,.86)}[role]
        z=zero.copy();x0,y0,x1,y1=roi;z[int(y0*h):int(y1*h),int(x0*w):int(x1*w)]=255;mask=soft(z,12)*protect;mask_source="authored ROI; semantic mask unavailable"
    # Preserve strong solar highlights from moving texture (prior duplicated sun defect).
    if role=="sky" and int(sid[1:])>=34:
        g=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
        hot=cv2.dilate(np.uint8(g>210)*255,np.ones((21,21),np.uint8))
        mask*=1-soft(hot,8)
    assert np.max(mask)>.01
    family="tavern" if role in ("lamp","fire") else "dawn" if int(sid[1:])>=34 else "village"
    executed={"painterly":0,"fx_v2":0,"generative_parallax":0,"reactive_controls":0};max_delta=0.
    def effect(i):
        c=context(i);v=ctrl(i);ph=i/max(1,n-1)
        p=painter.advected_atmosphere(im,family,ph,302+int(sid[1:]))
        if role in ("fire","lamp"):p=painter.firelight_breath(p,family,i,.038)
        if sid=="S015":p=painter.wet_reflection_ripple(p,ph,.035)
        q=fx.apply_frame(eid,p,c,{"strength":.35+.18*float(v["rms_n"])})
        executed["painterly"]+=1;executed["fx_v2"]+=1;executed["reactive_controls"]+=1
        return masked(im,q,mask,.8)
    gif=None;decoded=[]
    if return_mode:
        # Actual fresh GIF encoded then decoded, from a source-registered local treatment.
        ys,xs=np.where(mask>.10);assert len(xs)>20
        x0=max(0,int(xs.min())-3);x1=min(w,int(xs.max())+4);y0=max(0,int(ys.min())-3);y1=min(h,int(ys.max())+4)
        gif=folder/"return-animation.gif";frames=[]
        for k in range(36):
            q=effect(round(k*(n-1)/35))
            frames.append(Image.fromarray(cv2.cvtColor(q[y0:y1,x0:x1],cv2.COLOR_BGR2RGB)))
        frames[0].save(gif,save_all=True,append_images=frames[1:],duration=83,loop=0,disposal=2,optimize=False)
        with Image.open(gif) as f:decoded=[cv2.cvtColor(np.asarray(x.convert("RGB")),cv2.COLOR_RGB2BGR) for x in ImageSequence.Iterator(f)]
        assert len(decoded)>=2 and any(not np.array_equal(x,decoded[0]) for x in decoded[1:])
        ev.update(gif_sha256=sha(gif),gif_decoded_frames=len(decoded),gif_source_roi=[x0,y0,x1,y1])
    def frames():
        nonlocal max_delta
        for i in range(n):
            ph=i/max(1,n-1)
            if gif:
                q=im.copy();q[y0:y1,x0:x1]=decoded[min(len(decoded)-1,round(ph*(len(decoded)-1)))]
                q=masked(im,q,mask,.94)
            else:q=effect(i)
            max_delta=max(max_delta,float(np.mean(cv2.absdiff(im,q))))
            # Genuine depth-driven generative-engine spatial warp, conservative and different on each return.
            sign=-1 if int(sid[1:])%2 else 1
            dx=sign*.014*(ph-.5);dy=.003*math.sin(ph*math.pi)
            warped=gen.warp(q.astype(np.float32)/255,d,dx,dy,.85)
            executed["generative_parallax"]+=1
            yield np.uint8(np.clip(warped*255+.5,0,255))
    final=folder/(sid+".mp4");encode(final,frames(),n)
    assert max_delta>0 and all(v>0 for v in executed.values()) and (folder/"FX_LEDGER.json").is_file()
    ev.update(verify(final,n,folder,cv2.imread(str(a.inputs/(sid+".jpg")))),canonical_fx_id=eid,mask_role=role,mask_source=mask_source,engine_execution_counts=executed,fx_ledger_sha256=sha(folder/"FX_LEDGER.json"),source_local_delta=max_delta,control_bus_sha256=sha(a.inputs/"controls.json"))
    return ev
def transitions(a,by,controls):
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    painter=import_module("general.reusable.painterly-motion.hybrid_painterly_fx")
    p,r=base(a);ledger=load(a.previous/"R5_TRANSITION_LEDGER.json");assert len(ledger)==7
    result=[]
    for j in ledger:
        left,right=j["from"],j["to"];cut=by[right]["start_frame"]
        n=12;folder=a.out/(left+"-"+right);folder.mkdir()
        # Candidate bridge uses actual adjacent R5 moving plates; never replaces master.
        aa=list(decode(p,cut-n,n));bb=list(decode(p,cut,n));fx=FXExecutor(seed=302,ledger_path=folder/"FX_LEDGER.json",consumer="r5_transition_alternative")
        def frames():
            for i in range(n):
                progress=(i+1)/(n+1);c=controls[min(len(controls)-1,cut-n+i)]
                ctx=FXContext(t=(cut-n+i)/24,duration=n/24,frame_index=cut-n+i,fps=24,energy=c["rms_n"],transient=c["onset_n"])
                # Native approved FX plus independent painterly dissolve, both rendered and combined.
                x=fx.apply_transition("FX2-TRANS-021",aa[i],bb[i],progress,ctx)
                y=painter.pigment_dissolve(aa[i],bb[i],progress,302)
                yield cv2.addWeighted(x,.25,y,.75,0)
        final=folder/"alternative.mp4";encode(final,frames(),n)
        rec=verify(final,n,folder,aa[0]);rec.update(join=[left,right],master_cut_frame=cut,hero_side_unchanged=True,master_not_modified=True,fx_ledger_sha256=sha(folder/"FX_LEDGER.json"),canonical_effect="FX2-TRANS-021",painterly_effect="pigment_dissolve")
        dump(folder/"RECEIPT.json",rec);result.append(rec)
    return result
def master(a,by,controls):
    p,r=base(a);q=run(["ffmpeg","-hide_banner","-i",str(p),"-map","0:a:0","-af","loudnorm=I=-14:TP=-1:LRA=11:print_format=json","-f","null","-"],capture_output=True,text=True)
    j=q.stderr[q.stderr.rfind("{"):q.stderr.rfind("}")+1];loudness=json.loads(j);dump(a.out/"AUDIO_LOUDNESS.json",loudness)
    # Audio extraction is packet-copy only; verify the baseline AAC stream bit-for-bit.
    data=subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-map","0:a:0","-c:a","copy","-f","adts","-"])
    ah=hashlib.sha256(data).hexdigest();assert ah==r["audio_aac_sha256"]
    result=[]
    for sid in ("S035","S042"):
        s=by[sid];folder=a.out/sid;folder.mkdir();n=s["frames"]
        def frames():
            for i,f in enumerate(decode(p,s["start_frame"],n)):
                v=controls[min(len(controls)-1,s["start_frame"]+i)]
                # Deliberately bounded grade: preserve painterly texture and existing sunrise.
                weight=.10+.12*float(v["rms_n"]);lab=cv2.cvtColor(f,cv2.COLOR_BGR2LAB).astype(np.float32)
                lab[:,:,0]=np.clip(lab[:,:,0]*(1+.012*weight),0,255);lab[:,:,2]=np.clip(lab[:,:,2]+1.6*weight,0,255)
                graded=cv2.cvtColor(np.uint8(lab+.5),cv2.COLOR_LAB2BGR)
                yield cv2.addWeighted(f,.55,graded,.45,0)
        final=folder/(sid+".mp4");encode(final,frames(),n)
        rec=verify(final,n,folder,cv2.imread(str(a.inputs/(sid+".jpg"))));rec.update(shot=sid,audio_aac_sha256=ah,audio_processing=False,control_bus_sha256=sha(a.inputs/"controls.json"),grade="bounded dawn warmth and highlight preservation")
        dump(folder/"RECEIPT.json",rec);result.append(rec)
    return result
def main(a):
    boot_engine(a);cv2.setNumThreads(2)
    if a.mode=="prep":prep(a);return
    cfg=load(a.direction);assert cfg["parent_sha256"]==R5
    by,controls=context(a);a.out.mkdir(parents=True,exist_ok=True);rec=[]
    if a.mode in ("01","03","04"):
        sid={"01":"S001","03":"S003","04":"S016"}[a.mode];folder=a.out/sid
        r=godot(a,by[sid],{"01":"depth","03":"rig","04":"train"}[a.mode],folder);r["shot"]=sid;dump(folder/"RECEIPT.json",r);rec.append(r)
    elif a.mode in ("02","05"):
        shots=cfg["passes"][a.mode]["shots"]
        if a.mode=="05":shots=[s for i,s in enumerate(shots) if i%3==a.shard]
        for sid in shots:
            folder=a.out/sid;r=environment(a,by[sid],controls,folder,a.mode=="05");r["shot"]=sid;dump(folder/"RECEIPT.json",r);rec.append(r)
    elif a.mode=="06":rec=transitions(a,by,controls)
    elif a.mode=="07":rec=master(a,by,controls)
    else:raise ValueError(a.mode)
    assert rec
    summary={"pass":a.mode,"shard":a.shard,"candidate_count":len(rec),"technical_pass_count":sum(bool(r["technical_pass"]) for r in rec),"master_preserved":True,"master_sha256":R5,"engine_commit":PIN,"run_id":int(os.environ["GITHUB_RUN_ID"]),"creative_approval":False,"candidate_receipts":rec}
    dump(a.out/"PASS_RECEIPT.json",summary)
    print("R5 FULLSTACK PASS",json.dumps({k:v for k,v in summary.items() if k!="candidate_receipts"}),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["prep","01","02","03","04","05","06","07"])
    for k in ("engine","source","depth","masks","previous","inputs","direction","out"):p.add_argument("--"+k,type=Path)
    p.add_argument("--shard",type=int,default=0);main(p.parse_args())
