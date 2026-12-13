"""Coastal refinement. Canonical GodRender runtime is sole FX authority."""
import os,sys,json,math,hashlib,subprocess,bisect
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageDraw,ImageFont,ImageSequence
from render_native_workprint import ROOT,PROJECT,MEDIA,WORK,M,sha,run,stage,frames
from render.godrender_runtime import render_one
from general.reusable.fx_v2.executor import FXExecutor
from general.reusable.fx_v2.runtime import FXContext
from render.film_transitions import render_picture
W,H,FPS=M["width"],M["height"],M["fps"]
REPLACE={"S019":"B03-S01.png","S020":"ensemble.png","S033":"close.png"}
BANNED={"road.png","B03-S07.png","B03-S10.png"}
WATER={"harbor10.mp4","harbor.mp4","B03-S01.png","predawn.png","sunrise.png","B05-S08.png","B05-S09.png"}
GIF_SHOTS={"S001","S006","S022","S032","S043","S050"}
REG=Path("general/reusable/fx_v2/registry.json")
REGISTRY=json.loads(REG.read_text())["effects"]
FIRE="FX2-FIRE-002"
FONT="/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
def write(p,d): p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n")
def git(*args): return subprocess.check_output(["git",*args],text=True).strip()
def evidence(eid):
    v=REGISTRY[eid]; assert v["gate_status"]=="approved"
    imp=v["implementation"]; path=imp.get("path","general/reusable/fx_v2/runtime.py")
    return {"id":eid,"name":v["name"],"gate":v["gate_status"],"implementation":imp,
            "code_path":path,"git_blob":git("rev-parse","HEAD:"+path),"code_sha256":sha(Path(path)),"proofs":v.get("proofs",[])}
def shots():
    inventory={x["name"]:x["sha256"] for x in M["shots"]}
    rows=[]
    for x in M["shots"]:
        row=dict(x)
        if x["id"] in REPLACE:
            row.update(name=REPLACE[x["id"]],sha256=inventory[REPLACE[x["id"]]],source_start=0)
        assert row["name"] not in BANNED
        rows.append(row)
    assert sum(x["frames"] for x in rows)==7708
    return rows
def beats():
    p=WORK/"analysis"/"beat-this.json"
    assert sha(p)=="dbe486532197ca14b5615f1ad86751ae5b1d4d9b4a545ba123e5e3e70bb4e399"
    j=json.loads(p.read_text()); assert j["source_sha256"]==M["audio_sha256"] and j["engine"]=="beat_this_onnx"
    b=sorted(float(t) for t in j["beat_positions_seconds"]);assert len(b)==510
    return b
def nearest(b,t):
    i=bisect.bisect_left(b,t)
    return min(b[max(0,i-1):i+1],key=lambda x:abs(x-t))
def region(roi,strength,opacity): return {"roi":roi,"strength":strength,"opacity":opacity}
def treatment(x):
    n=x["name"]; i=int(x["id"][1:]); fx={}
    if n in WATER:
        fx["FX2-MOTION-003"]=region([0,.66,1,.98],.55,.8)
        fx["FX2-LIGHT-002"]=region([.08,.02,.94,.47],.4,.55)
        if n in {"sunrise.png","predawn.png","B05-S08.png","B05-S09.png"}:
            fx["FX2-ATM-021"]=region([0,.03,1,.38],.3,.2)
    else:
        fx["FX2-LIGHT-023"]=region([0,.05,.28,.73],.55,.38)
        fx["FX2-LIGHT-028"]=region([0,0,1,1],.4,.42)
        if i in {6,14,22,24,30,32,34,43,45}:
            fx["FX2-LIGHT-021"]=region([0,.15,.30,.75],.5,.45)
    return fx
def gif_layer(out):
    ledger=out/"GIF_EXECUTION_LEDGER.json"
    fx=FXExecutor(seed=302,ledger_path=ledger,consumer="montana_negra_gif_layer")
    seq=[]
    for i in range(48):
        ctx=FXContext(t=i/12,duration=4,frame_index=i,fps=12,energy=.55,transient=.2)
        f=fx.apply_frame(FIRE,np.zeros((360,640,3),np.uint8),ctx,{"strength":.5})
        f=np.uint8(f.astype(np.float32)*(max(0.0,math.sin(math.pi*i/47))**.5))
        seq.append(Image.fromarray(cv2.cvtColor(f,cv2.COLOR_BGR2RGB)))
    path=out/"gold_ember_loop.gif"
    seq[0].save(path,save_all=True,append_images=seq[1:],duration=83,loop=0,optimize=False)
    with Image.open(path) as im:
        decoded=[cv2.cvtColor(np.array(f.convert("RGB")),cv2.COLOR_RGB2BGR) for f in ImageSequence.Iterator(im)]
    assert len(decoded)>=12 and len({hashlib.sha256(f.tobytes()).hexdigest() for f in decoded})>10
    receipt={"effect":evidence(FIRE),"gif_sha256":sha(path),"decoded_frames":len(decoded),
             "frame_duration_ms":83,"composite":"screen blend of decoded GIF; black transparent","ledger":ledger.name}
    write(out/"GIF_RECEIPT.json",receipt)
    return decoded,receipt
def title_card(intro):
    im=Image.new("RGBA",(W,H),(0,0,0,0));d=ImageDraw.Draw(im)
    main=ImageFont.truetype(FONT,64);sub=ImageFont.truetype(FONT,25);y=H-185
    d.rounded_rectangle((W//2-350,y-17,W//2+350,y+115),radius=9,fill=(9,13,20,152))
    d.text((W//2,y),"Montaña Negra",font=main,anchor="mt",fill=(249,226,182,255),stroke_width=1,stroke_fill=(20,15,12,255))
    d.line((W//2-116,y+73,W//2+116,y+73),fill=(214,169,94,220),width=2)
    d.text((W//2,y+83),"LA LUNA DE FLORIDA" if intro else "GRACIAS POR ESCUCHAR",font=sub,anchor="mt",fill=(241,228,202,245))
    rgba=np.array(im);return rgba[:,:,:3][:,:,::-1].copy(),rgba[:,:,3].astype(np.float32)/255
def polish(src,dst,x,seq,b):
    title=x["id"] in {"S001","S050"}; intro=x["id"]=="S001";use_gif=x["id"] in GIF_SHOTS
    overlay,mask=title_card(intro) if title else (None,None)
    cap=cv2.VideoCapture(str(src));assert cap.isOpened()
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(dst)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE);gif_changed=title_changed=0
    try:
        for i in range(x["frames"]):
            ok,f=cap.read();assert ok and f.shape==(H,W,3);t=(x["start_frame"]+i)/FPS
            if use_gif:
                layer=seq[int(i/2)%len(seq)]
                x0,y0,x1,y1=(0,0,W,H) if title else (0,0,int(W*.31),int(H*.64))
                crop=f[y0:y1,x0:x1];orig=crop.copy();g=cv2.resize(layer,(x1-x0,y1-y0)).astype(np.float32)/255
                pulse=.45+.30*math.exp(-((t-nearest(b,t))/.12)**2)
                crop[:]=np.uint8(255-(255-crop.astype(np.float32))*(1-g*pulse))
                gif_changed+=int(np.any(crop!=orig))
            if title:
                before=f.copy();total=x["frames"]
                k=min(1,i/24,max(0,(min(total,160)-i)/24)) if intro else min(1,max(0,(i-max(0,total-144))/30))
                alpha=(mask*k)[...,None];f=np.uint8(f*(1-alpha)+overlay*alpha)
                title_changed+=int(np.any(f!=before))
            proc.stdin.write(f.tobytes())
    finally:
        cap.release();proc.stdin.close()
    assert proc.wait()==0 and frames(dst)==x["frames"]
    assert not use_gif or gif_changed>0
    assert not title or title_changed>0
    return {"gif_changed_frames":gif_changed,"title_changed_frames":title_changed,"channel":"Montaña Negra" if title else None}
def render_rows(rows,out):
    stage();out.mkdir(exist_ok=True);b=beats();seq,gifrec=gif_layer(out) if any(x["id"] in GIF_SHOTS for x in rows) else (None,None)
    for x in rows:
        source=MEDIA/x["name"];assert sha(source)==x["sha256"]
        video=source.suffix==".mp4"
        if video and x["source_start"]:
            trim=MEDIA/(x["id"]+"-refine.mkv")
            run("ffmpeg","-v","error","-y","-ss",x["source_start"],"-i",source,"-map","0:v:0","-an","-frames:v",x["frames"],"-c:v","ffv1",trim);source=trim
        fx=treatment(x)
        rec={"id":x["id"],"mode":"video_fx" if video else "still_fx","seconds":x["frames"]/FPS,"start_frame":x["start_frame"],"fx_ids":list(fx),"fx_regions":fx}
        if x["id"]=="S050":
            # Native American Empire illustration-stage shader, using exact sunrise source.
            # An authored lower-water matte, not a claimed SAM/depth output.
            matte=MEDIA/"revision_water_matte.png";mask=np.zeros((H,W),np.uint8)
            mask[int(H*.63):]=255;mask=cv2.GaussianBlur(mask,(0,0),12);assert cv2.imwrite(str(matte),mask)
            rec.update(mode="godot",scene="worlds/illustration-stage/godot/stage.tscn",
                godot_inputs={"source":{"path":source.relative_to(ROOT).as_posix(),"sha256":sha(source)},
                             "window":{"path":matte.relative_to(ROOT).as_posix(),"sha256":sha(matte)}},
                godot_parameters={"fps":24.0,"duration":7.5,"zoom_from":1.015625,"zoom_to":1.0390625,
                "pan_x":.0078125,"pan_y":0.0,"depth_shift":0.0,"rain_strength":0.0,"haze_strength":.25,"reflection_strength":.625,"practical_strength":0.0})
        else:
            rec["video" if video else "image"]={"path":source.relative_to(ROOT).as_posix(),"sha256":sha(source)}
            if video:rec["preserve_video_timing"]=True
            else:rec["camera_move"]=[[1.025,.5,.5],[1.065,.5,.5]] if int(x["id"][1:])%2 else [[1.06,.5,.5],[1.02,.5,.5]]
        ledger=out/(x["id"]+".FX_LEDGER.json");os.environ["GODRENDER_EXECUTION_LEDGER"]=str(ledger)
        receipt=render_one(M,rec,ROOT,out)
        assert ledger.exists() and receipt["fx_executed"]==list(fx)
        src=out/receipt["video"];dst=out/(x["id"]+".review.mp4")
        receipt.update(polish(src,dst,x,seq,b),review_sha256=sha(dst),review_frames=frames(dst),source_name=x["name"],original_source_sha256=x["sha256"],replacement_from=next((q["name"] for q in M["shots"] if q["id"]==x["id"]),None),fx_details=[evidence(e) for e in fx],fx_ledger_sha256=sha(ledger),gif=gifrec if x["id"] in GIF_SHOTS else None)
        if x["id"]=="S050":
            assert receipt.get("godot_graphical_output") and receipt.get("godot_pre_fx_moving_frames",0)>0
            receipt["godot_shader_sha256"]=sha(ROOT/"worlds/illustration-stage/godot/stage.gdshader")
        write(out/(x["id"]+".receipt.json"),receipt);src.unlink()
        print("REVISION SHOT PASS",x["id"],x["name"],receipt["fx_executed"],receipt["gif_changed_frames"],flush=True)
def joins(rows,b):
    plan={}
    for i,x in enumerate(rows[:-1]):
        # Keep authored edit clock; begin selected transitions near measured beats.
        if i%2==0 or x["name"] in WATER or rows[i+1]["name"] in WATER:
            end=x["end_frame_exclusive"];target=nearest(b,(end-12)/FPS)
            span=max(8,min(22,end-round(target*FPS)))
            plan[x["id"]]={"id":"FX2-TRANS-032","frames":span,"params":{}}
    return plan
def assemble():
    out=WORK/"final";out.mkdir(exist_ok=True);rows=shots();b=beats()
    clips=[];receipts=[]
    for i,x in enumerate(rows):
        d=WORK/"shards"/("revision-shard-"+str(i//5));p=d/(x["id"]+".review.mp4");q=json.loads((d/(x["id"]+".receipt.json")).read_text())
        assert sha(p)==q["review_sha256"] and q["review_frames"]==x["frames"] and q["original_source_sha256"]==x["sha256"]
        assert sha(d/(x["id"]+".FX_LEDGER.json"))==q["fx_ledger_sha256"]
        clips.append((x["id"],p,x["frames"]));receipts.append(q)
    plan=joins(rows,b);picture=out/"picture.mp4";ledger=out/"TRANSITION_EXECUTION_LEDGER.json"
    transitions=render_picture(clips,plan,width=W,height=H,fps=FPS,output=picture,ledger=ledger)
    assert frames(picture)==7708 and len(transitions)==len(plan)
    audio=WORK/"original.wav";assert sha(audio)==M["audio_sha256"]
    master=out/"La_Luna_Montana_Negra_Rev2.mp4"
    run("ffmpeg","-v","error","-y","-i",picture,"-i",audio,"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","320k","-movflags","+faststart",master)
    assert frames(master)==7708
    run("ffmpeg","-v","error","-xerror","-i",master,"-f","null","-")
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(master)]))
    v=next(s for s in probe["streams"] if s["codec_type"]=="video");a=next(s for s in probe["streams"] if s["codec_type"]=="audio")
    assert a["channels"]==2 and abs(float(a["duration"])-float(v["duration"]))<.1
    for t in transitions:t["fx"]=evidence(t["effect_id"]);t["nearest_beat_seconds"]=nearest(b,t["start_frame"]/FPS)
    write(out/"FX_RENDER_RECEIPT.json",{"status":"TECHNICAL_REVISION_PASS_VISUAL_REVIEW_PENDING","commit":git("rev-parse","HEAD"),"run_id":os.environ["GITHUB_RUN_ID"],"frames":7708,"audio_sha256":sha(audio),"master_sha256":sha(master),"source_run":49015984901,"beat_analysis_sha256":sha(WORK/"analysis"/"beat-this.json"),"beat_usage":"transition onset and GIF intensity; cut clock preserved; not lyric recut","removed":REPLACE,"shots":receipts,"transitions":transitions,"creative_approval":False,"recipe_inspiration":["RCP-FIRELIT-INTERIOR","RCP-RAINY-WATERFRONT (water only, no rain)","RCP-TRANSPARENT-HANDOFF (transition intent, not full stack)"],"registry_sha256":sha(REG)})
    import shutil
    evidence_dir=out/"execution-receipts";evidence_dir.mkdir()
    for i in range(10):
        d=WORK/"shards"/("revision-shard-"+str(i))
        dest=evidence_dir/d.name;dest.mkdir()
        for f in d.iterdir():
            if f.suffix in {".json",".gif"}:shutil.copy2(f,dest/f.name)
    picture.unlink();print("REVISION MASTER PASS",len(receipts),len(transitions),sha(master),flush=True)
if __name__=="__main__":
    mode=sys.argv[1]
    if mode=="proof":
        rows=shots();out=WORK/"proof";render_rows([rows[0],rows[18],rows[-1]],out)
        clips=[(x["id"],out/(x["id"]+".review.mp4"),x["frames"]) for x in [rows[0],rows[18],rows[-1]]]
        render_picture(clips,{"S001":{"id":"FX2-TRANS-032","frames":16,"params":{}},"S019":{"id":"FX2-TRANS-032","frames":18,"params":{}}},width=W,height=H,fps=FPS,output=out/"transition-proof.mp4",ledger=out/"PROOF_TRANSITION_LEDGER.json")
    elif mode=="shard":
        g=int(sys.argv[2]);render_rows(shots()[g*5:g*5+5],WORK/"shard")
    elif mode=="assemble":assemble()
    else:raise ValueError(mode)
