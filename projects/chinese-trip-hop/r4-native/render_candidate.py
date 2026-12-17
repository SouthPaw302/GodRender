#!/usr/bin/env python3
"""Real full-length Godot candidates. R3 remains the baseline until director review."""
import argparse,json,os,shutil,subprocess,sys
from pathlib import Path
import cv2,numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from revision2_depth import rows,sha,load,dump,save,boot_engine,PIN

R3=50004322488
W,H,FPS=1280,720,24
SHOTS={"S005":("radio interior",0,0,0,0),"S007":("classroom window",0,0,0,0),"S008":("lamplit radio",0,0,0,0),"S016":("approaching train",-46,13,1.16,1),"S033":("departing train",-27,-9,.86,1),"S034":("dawn valley",0,0,0,0)}
def call(args,**kw):return subprocess.run(args,check=True,**kw)
def mask_image(p,w=W,h=H):
    return cv2.resize(cv2.imread(str(p),0),(w,h),interpolation=cv2.INTER_NEAREST)
def main(a):
    boot_engine(a)
    cv2.setNumThreads(2)
    from importlib import import_module
    ops=import_module("general.reusable.depth-parallax-25d.depth_parallax_25d")
    plan=load(a.plan/"LYRIC_EDIT_PASS_RECEIPT.json")
    s=next(x for x in plan["shots"] if x["id"]==a.shot)
    aid=s["asset_id"];N=s["frames"];assert s["worker"]==a.worker
    label,dx,dy,scale,needs_train=SHOTS[a.shot]
    row=next(x for x in rows(a.source) if x["id"]==aid)
    source=a.source/row["path"];assert sha(source)==row["sha256"]
    d=a.depth/aid/"depth.png";dr=load(a.depth/aid/"receipt.json")
    assert dr["run_id"]==49987242147 and dr["source_sha256"]==row["sha256"] and sha(d)==dr["outputs"]["depth.png"]
    mf=a.masks/aid;mr=load(mf/"SEGMENTATION_PASS_RECEIPT.json")
    assert mr["run_id"]==49992675459 and mr["depth_sha256"]==sha(d) and mr["source_sha256"]==row["sha256"]
    prior=a.prior/a.shot;receipt=load(prior/"CAMERA_DIRECTION_RECEIPT.json")
    assert receipt["revision"]==3 and receipt["run_id"] in (50003172249,R3) and receipt["source_sha256"]==row["sha256"] and receipt["frames"]==N and receipt["start_frame"]==s["start"] and sha(prior/(a.shot+".mp4"))==receipt["video_sha256"]
    a.out.mkdir(parents=True,exist_ok=True)
    temp=a.out/"scene";temp.mkdir()
    source_dir=a.engine/"worlds/illustration-stage/godot"
    shutil.copy2(source_dir/"project.godot",temp/"project.godot")
    project=(temp/"project.godot").read_text().replace("res://stage.tscn","res://world.tscn")
    (temp/"project.godot").write_text(project)
    for name in ("world.gd","world.tscn"):shutil.copy2(Path(__file__).parent/name,temp/name)
    # Extend the existing native stage shader, retain its canonical lighting/weather controls.
    shader=(source_dir/"stage.gdshader").read_text()
    anchor="uniform sampler2D depth_tex"
    assert anchor in shader and "vec3 c=texture(source_tex,uv).rgb;" in shader
    shader=shader.replace(anchor,"uniform sampler2D sky_tex : filter_linear, repeat_disable;\nuniform float cloud_travel=0.0;\n"+anchor,1)
    shader=shader.replace("vec3 c=texture(source_tex,uv).rgb;", """vec3 c=texture(source_tex,uv).rgb;
    float cloud_mask=smoothstep(0.12,0.9,texture(sky_tex,u).r)*(1.0-protect);
    vec2 cloud_uv=clamp(uv-vec2(cloud_travel*q,0.0015*sin(t*0.6)),vec2(0.002),vec2(0.998));
    c=mix(c,texture(source_tex,cloud_uv).rgb,cloud_mask*0.85);
    float soft_fog=0.5+0.5*sin(uv.x*13.0+uv.y*20.0-t*0.38);
    c=mix(c,vec3(0.44,0.49,0.54),cloud_mask*soft_fog*haze_strength*0.10);""",1)
    (temp/"stage.gdshader").write_text(shader)
    textures={};masks={}
    def add(role,im):
        p=temp/(role+".png");save(p,im);textures[role]={"path":str(p.resolve()),"sha256":sha(p)}
    for name,m in mr["masks"].items():
        mp=mf/(name+".png");assert sha(mp)==m["sha256"];masks[name]=mask_image(mp)
    def m(name):return masks.get(name,np.zeros((H,W),np.uint8))
    img=cv2.resize(cv2.imread(str(source)),(W,H));depth=cv2.resize(cv2.imread(str(d),-1),(W,H))
    # Godot samples normalized 8-bit depth; keep 16-bit original digest in receipt.
    add("depth",(depth/257).astype(np.uint8))
    for role,name in (("subject","character"),("window","window"),("lamp","lamp"),("foreground","foreground"),("sky","sky")):add(role,m(name))
    train=None
    if needs_train:
        tm=m("train");assert np.count_nonzero(tm)>100,"missing verified train mask"
        alpha=np.uint8(np.clip(ops.signed_distance_alpha(tm,3)*255,0,255))
        yy,xx=np.where(tm>0);x0=max(0,int(xx.min())-8);x1=min(W,int(xx.max())+9);y0=max(0,int(yy.min())-8);y1=min(H,int(yy.max())+9)
        rgba=np.dstack((img,alpha));add("train",rgba[y0:y1,x0:x1])
        add("occluder",np.dstack((img,cv2.GaussianBlur(m("character"),(0,0),2))))
        clean=ops.inpaint_background(img,cv2.dilate(tm,np.ones((7,7),np.uint8)))
        add("source",clean);train={"center":[(x0+x1)/2,(y0+y1)/2],"travel":[dx,dy],"scale_end":scale,"train_mask_sha256":mr["masks"]["train"]["sha256"]}
    else:add("source",img)
    cfg={"fps":FPS,"frames":N,"textures":textures,"parameters":{"fps":FPS,"duration":N/FPS,"start":s["start"]/FPS,"zoom_from":1.0,"zoom_to":1.0,"pan_x":0.0,"pan_y":0.0,"depth_shift":0.0,"rain_strength":.45 if a.shot in ("S005","S007") else 0.0,"haze_strength":.85,"practical_strength":1.0 if "lamp" in masks else 0.0,"reflection_strength":.65 if "window" in masks else 0.0,"fade_out":0.0,"has_depth":True,"has_window":"window" in masks,"has_foreground":"foreground" in masks,"cloud_travel":.045 if "sky" in masks else 0.0}}
    if train:cfg["train"]=train
    config=a.out/"SCENE_CONFIG.json";dump(config,cfg)
    consumption=a.out/"GODOT_CONSUMPTION.json"
    env={**os.environ,"LIBGL_ALWAYS_SOFTWARE":"1","GODRENDER_SCENE_CONFIG":str(config.resolve()),"GODRENDER_SCENE_RECEIPT":str(consumption.resolve())}
    log=a.out/"godot.log";avi=temp/"native.avi"
    with log.open("w") as f:
        call(["godot","--headless","--path",str(temp),"--editor","--import","--quit"],stdout=f,stderr=subprocess.STDOUT,timeout=90,env=env)
        call(["xvfb-run","-a","-s","-screen 0 1920x1080x24","godot","--rendering-method","gl_compatibility","--path",str(temp),"--write-movie",str(avi.resolve()),"--fixed-fps","24","--quit-after",str(N),"res://world.tscn"],stdout=f,stderr=subprocess.STDOUT,timeout=900,env=env)
    assert avi.is_file() and avi.stat().st_size>10000
    c=load(consumption);assert c["loaded_textures"]=={k:v["sha256"] for k,v in textures.items()} and c["object_path"]==bool(train)
    assert c["rendering_method"]=="gl_compatibility"
    final=a.out/(a.shot+".mp4")
    call(["ffmpeg","-v","error","-xerror","-y","-i",str(avi),"-map","0:v:0","-an","-c:v","libx264","-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",str(final)])
    cap=cv2.VideoCapture(str(final));count=0;prev=None;diff=[];samples=[]
    while True:
        ok,im=cap.read()
        if not ok:break
        assert im.shape==(H,W,3)
        small=cv2.resize(im,(320,180),interpolation=cv2.INTER_AREA)
        if prev is not None:diff.append(float(np.mean(cv2.absdiff(small,prev))))
        if count in (0,N//2,N-1):samples.append(small)
        prev=small;count+=1
    cap.release()
    assert count==N and len(samples)==3 and max(diff)>.001
    qc=call(["ffmpeg","-hide_banner","-i",str(final),"-vf","blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-60dB:d=0.5","-an","-f","null","-"],capture_output=True,text=True)
    events=[x for x in qc.stderr.splitlines() if "black_start:" in x or "freeze_start:" in x or "freeze_end:" in x]
    (a.out/"BLACK_FREEZE_LOG.txt").write_text("\n".join(events)+"\n")
    cap=cv2.VideoCapture(str(prior/(a.shot+".mp4")));prior_frames=[]
    for k in (0,N//2,N-1):
        cap.set(cv2.CAP_PROP_POS_FRAMES,k);ok,im=cap.read();assert ok;prior_frames.append(cv2.resize(im,(320,180)))
    cap.release()
    save(a.out/"R3_TOP_GODOT_BOTTOM.jpg",cv2.vconcat([cv2.hconcat(prior_frames),cv2.hconcat(samples)]))
    rec={"schema":"godrender.r4.native-candidate.v1","status":"TECHNICAL_CANDIDATE_VISUAL_REVIEW_PENDING" if not events else "REVIEW_REQUIRED","shot":a.shot,"asset":aid,"direction":label,"frames":N,"fps":FPS,"start_frame":s["start"],"run_id":int(os.environ["GITHUB_RUN_ID"]),"engine_commit":PIN,"source_sha256":row["sha256"],"depth_sha256":sha(d),"mask_receipt_sha256":sha(mf/"SEGMENTATION_PASS_RECEIPT.json"),"parent_run":R3,"parent_video_sha256":receipt["video_sha256"],"video_sha256":sha(final),"native_graphical":True,"native_object_path":train,"renderer":c["renderer"],"scene_consumption_sha256":sha(consumption),"mean_adjacent_luma_proxy":float(np.mean(diff)),"events":events,"creative_approval":False,"full_film_rendered":False}
    dump(a.out/"NATIVE_SHOT_RECEIPT.json",rec)
    # Preserve exact executable scene, inputs and output receipt, not large intermediate AVI/cache.
    avi.unlink()
    shutil.rmtree(temp/".godot",ignore_errors=True)
    print("R4 GODOT CANDIDATE",json.dumps(rec),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for x in ["engine","source","plan","depth","masks","prior","out"]:p.add_argument("--"+x,type=Path,required=True)
    p.add_argument("--shot",choices=list(SHOTS),required=True);p.add_argument("--worker",type=int,required=True);main(p.parse_args())
