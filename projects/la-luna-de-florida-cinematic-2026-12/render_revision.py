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
# Reviewed output-space regions, conservatively inside visible sky/water.
# Preserve original characters and hard cut clock; no invented source plates.
SKY={
  26:[.67,.02,.98,.17],27:[.80,.02,.98,.24],28:[.65,.02,.98,.20],
  29:[.73,.01,.99,.19],30:[.80,.02,.99,.20],31:[.68,.02,.98,.22],
  32:[.73,.02,.98,.21],33:[.82,.02,.99,.20],34:[.65,.01,.98,.24],
  35:[.84,.01,.99,.17],36:[.66,.01,.98,.17],37:[.68,.01,.98,.22],
  38:[.70,.02,.98,.24],39:[.82,.02,.99,.20],40:[.64,.01,.98,.26],
  41:[.36,.01,.98,.30],42:[.80,.01,.99,.22],43:[.78,.01,.99,.21],
  44:[.68,.02,.98,.24],45:[.83,.01,.99,.17],46:[.54,.01,.98,.32],
  47:[.76,.01,.98,.15],48:[.80,.01,.99,.15],49:[.72,.01,.99,.22],
  50:[.45,.02,.98,.35]}
WATER_ROI={
  26:[.78,.39,.98,.54],31:[.65,.47,.98,.72],32:[.80,.43,.98,.65],
  33:[.87,.46,.99,.83],34:[.74,.40,.96,.58],38:[.77,.45,.99,.97],
  39:[.87,.45,.99,.84],40:[.64,.49,.99,.94],41:[.40,.64,.99,.97],
  42:[.80,.46,.99,.67],44:[.72,.46,.98,.69],46:[.69,.54,.99,.94],
  49:[.77,.50,.99,.70],50:[.45,.64,.99,.95]}
GODOT_SKY={26,28,31,32,33,34,36,37,38,39,40,41,43,45,46,47,48,49,50}
# Authored source-space subject prompts derived from decoded Revision 3 contact sheet.
SUBJECT_BOXES={
26:[.08,.05,.64,.99],28:[.02,.02,.64,.98],31:[.02,.02,.63,.99],
32:[.03,.02,.64,.99],33:[.03,.01,.72,.99],34:[.03,.01,.70,.98],
36:[.02,.05,.67,.99],37:[.02,.02,.68,.99],38:[.02,.02,.66,.99],
39:[.02,.02,.73,.99],40:[.04,.12,.62,.99],43:[.02,.02,.74,.99],
45:[.02,.06,.65,.99],47:[.02,.12,.83,.99],48:[.02,.02,.75,.99],
49:[.02,.01,.72,.99]}
# Wide harbor plates contain no focal person; no fabricated SAM evidence.
SKY.update({31:[.54,.0,1,.38],32:[.54,0,1,.35],33:[.64,0,1,.40],
34:[.60,0,1,.36],36:[.52,0,1,.35],37:[.60,0,1,.35],
38:[.60,0,1,.40],39:[.65,0,1,.40],40:[.43,0,1,.44],
41:[.10,0,1,.44],43:[.65,0,1,.35],45:[.68,0,1,.35],
46:[.32,0,1,.47],47:[.35,0,1,.43],48:[.62,0,1,.39],
49:[.59,0,1,.42],50:[.28,0,1,.44]})
GIF_SHOTS.update({"S026","S028","S030","S031","S032","S034","S036","S037","S038","S040","S041","S045","S046","S047","S048","S049"})

DRESS={26:[.29,.55,.61,.95],27:[.15,.25,.43,.56],42:[.11,.20,.40,.54],
       43:[.23,.52,.45,.91],48:[.39,.46,.66,.90],49:[.13,.54,.45,.93]}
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
    # Extend real motion S025 10->13s; borrow one second each from next 3 stills.
    # Source contains a 10s harbor opening followed by 10s actual dancing.
    # S025 plays 7–20s (3s harbor + 10s dance); reprise 13–20s at S044.
    # The intentional reprise avoids changing still order or the song clock.
    delta={"S025":72,"S026":-24,"S027":-24,"S028":-24,"S044":-72,"S045":72}
    clock=0
    for row in rows:
        row["frames"]+=delta.get(row["id"],0)
        if row["id"]=="S025":row["source_start"]=7
        if row["id"]=="S044":row["source_start"]=13
        row["start_frame"]=clock;clock+=row["frames"];row["end_frame_exclusive"]=clock
    assert clock==7708 and all(x["frames"]>0 for x in rows)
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
    if i>=26:
        # Layered environment treatment: independent atmospheric motion,
        # local animated light and gentle pixel displacement. No sky replacement.
        sky=SKY.get(i)
        if sky:
            fx["FX2-MOTION-002"]=region(sky,.95,.78)
            fx["FX2-ATM-001"]=region(sky,.65,.65)
            fx["FX2-ATM-021"]=region(sky,.40,.28)
            fx["FX2-LIGHT-002"]=region(sky,.50,.40)
        if i in WATER_ROI:
            water=WATER_ROI[i]
            fx["FX2-MOTION-003"]=region(water,.85,.78)
            fx["FX2-SURFACE-022"]=region(water,.7,.48)
            fx["FX2-SURFACE-023"]=region(water,.6,.35)
        if i in DRESS:
            fx["FX2-MOTION-024"]=region(DRESS[i],.4,.32)
        if i in {26,28,29,30,34,36,37,43,45,47,48}:
            fx["FX2-LIGHT-021"]=region([.03,.14,.24,.70],.65,.40)
        if i in {36,45,48}:
            fx["FX2-LIGHT-027"]=region([.02,.02,.30,.48],.5,.22)
        if i in {42,43,45,46,47,48,49}:
            # Match the existing dawn progression without changing the source
            # order or pretending nighttime plates are daylight.
            fx["FX2-LIGHT-025"]=region([0,0,1,1],.3,.12)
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
def night_grade(f, amount):
    # Match the surrounding moonlit waterfront: cool the ambient plate,
    # retain warm local practicals and the red costume, no fabricated moon.
    b,g,r=cv2.split(f.astype(np.float32)/255)
    lum=.114*b+.587*g+.299*r
    ambient=np.stack([.52*b+.12*lum,.31*g+.07*lum,.24*r+.035*lum],axis=2)
    h,w=f.shape[:2]
    yy,xx=np.mgrid[0:h,0:w].astype(np.float32);yy/=h;xx/=w
    # Preserve red fabric and plausible warm lanterns on the tavern side,
    # never the yellow daylight sky or the broad sunlit water.
    red=np.clip((r-g-.10)*5,0,1)*np.clip((r-b-.14)*5,0,1)*np.clip((yy-.18)*7,0,1)
    lamp=np.clip((r-b-.15)*4,0,1)*np.clip((lum-.48)*4,0,1)*np.clip((.46-xx)*5,0,1)*np.clip((yy-.12)*5,0,1)
    warm=np.clip(np.maximum(red*.72,lamp*.75),0,.76)
    warm_target=(f.astype(np.float32)/255)*np.array([.59,.61,.79],np.float32)
    target=ambient*(1-warm[...,None])+warm_target*warm[...,None]
    out=(f.astype(np.float32)/255)*(1-amount)+target*amount
    return np.uint8(np.clip(out*255,0,255))
def polish(src,dst,x,seq,b):
    title=x["id"] in {"S001","S050"}; intro=x["id"]=="S001";use_gif=x["id"] in GIF_SHOTS
    overlay,mask=title_card(intro) if title else (None,None)
    cap=cv2.VideoCapture(str(src));assert cap.isOpened()
    cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(dst)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE);gif_changed=title_changed=0
    try:
        for i in range(x["frames"]):
            ok,f=cap.read();assert ok and f.shape==(H,W,3);t=(x["start_frame"]+i)/FPS
            # Maintain night through S045. S044 is originally golden-day footage:
            # blue-hour grade its actual frames, preserve warm local practical lights.
            sid=int(x["id"][1:])
            if sid==44 or (sid==25 and i>=72):
                f=night_grade(f, .96)
            if use_gif:
                layer=seq[int(i/2)%len(seq)]
                x0,y0,x1,y1=(0,0,W,H) if title else (0,0,int(W*.25),int(H*.58))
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
    return {"gif_changed_frames":gif_changed,"title_changed_frames":title_changed,"channel":"Montaña Negra" if title else None,"night_grade":x["id"] in {"S025","S044"}}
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
        i=int(x["id"][1:])
        if i in GODOT_SKY:
            assert not video
            # The existing American Empire illustration-stage shader.
            # Authored soft environmental window matte, not SAM or depth inference.
            # Actual fresh depth/segmentation on the original source, then
            # region-specific sky matte, preserving the moon and foreground.
            from coastal_spatial import prepare_inputs
            inputs=prepare_inputs(source,x["id"],SKY[i],SUBJECT_BOXES.get(i),i>=46,MEDIA,ROOT)
            z0,z1=(1.015625,1.03125) if i%2 else (1.03125,1.015625)
            import shutil
            shutil.copy2(ROOT/inputs["analysis"]["path"],out/(x["id"]+".spatial.json"))
            rec.update(mode="godot",scene="worlds/illustration-stage/godot/stage.tscn",
                godot_inputs=inputs,
                godot_parameters={"fps":24.0,"duration":math.ceil(x["frames"]/FPS*8)/8,
                "zoom_from":z0,"zoom_to":z1,"pan_x":.00390625,"pan_y":0.0,
                "depth_shift":.015625,"rain_strength":0.0,"haze_strength":.375,
                "reflection_strength":0.0,"practical_strength":0.0,
                "coastal_cloud_strength":.875,"coastal_moon_strength":.5 if i<46 else 0.0})
        else:
            rec["video" if video else "image"]={"path":source.relative_to(ROOT).as_posix(),"sha256":sha(source)}
            if video:rec["preserve_video_timing"]=True
            else:rec["camera_move"]=[[1.025,.5,.5],[1.065,.5,.5]] if int(x["id"][1:])%2 else [[1.06,.5,.5],[1.02,.5,.5]]
        ledger=out/(x["id"]+".FX_LEDGER.json");os.environ["GODRENDER_EXECUTION_LEDGER"]=str(ledger)
        receipt=render_one(M,rec,ROOT,out)
        assert ledger.exists() and receipt["fx_executed"]==list(fx)
        src=out/receipt["video"];dst=out/(x["id"]+".review.mp4")
        receipt.update(polish(src,dst,x,seq,b),review_sha256=sha(dst),review_frames=frames(dst),source_start_seconds=x["source_start"],source_name=x["name"],original_source_sha256=x["sha256"],replacement_from=next((q["name"] for q in M["shots"] if q["id"]==x["id"]),None),fx_details=[evidence(e) for e in fx],fx_ledger_sha256=sha(ledger),gif=gifrec if x["id"] in GIF_SHOTS else None)
        if i in GODOT_SKY:
            assert receipt.get("godot_graphical_output") and receipt.get("godot_pre_fx_moving_frames",0)>0
            receipt["godot_shader_sha256"]=sha(ROOT/"worlds/illustration-stage/godot/stage.gdshader")
        write(out/(x["id"]+".receipt.json"),receipt);src.unlink()
        print("REVISION SHOT PASS",x["id"],x["name"],receipt["fx_executed"],receipt["gif_changed_frames"],flush=True)
def joins(rows,b):
    plan={}
    for i,x in enumerate(rows[:-1]):
        # Keep authored edit clock; begin selected transitions near measured beats.
        # Natural direct cuts: no distortion/morph. The registry dissolve is still proof-required.
        # Preserve every original cut clock and allow movement within the shot to carry the edit.
        pass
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
    assert frames(picture)==7708 and len(transitions)==len(plan)==0
    write(out/"EDIT_CUT_RECEIPT.json",{"method":"native render_picture direct cuts","cut_count":49,"clock_preserved":True,"cuts":[{"outgoing":a["id"],"incoming":b["id"],"frame":a["end_frame_exclusive"]} for a,b in zip(rows,rows[1:])],"retained_source_run":49064449974,"retained_shots":[x["id"] for x in rows if x["id"] not in {"S025","S044"}],"corrected_source_trims":{"S025":[7,20],"S044":[13,20]}})
    audio=WORK/"original.wav";assert sha(audio)==M["audio_sha256"]
    master=out/"La_Luna_Montana_Negra_Rev4_FINAL.mp4"
    run("ffmpeg","-v","error","-y","-i",picture,"-i",audio,"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","320k","-movflags","+faststart",master)
    assert frames(master)==7708
    run("ffmpeg","-v","error","-xerror","-i",master,"-f","null","-")
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(master)]))
    v=next(s for s in probe["streams"] if s["codec_type"]=="video");a=next(s for s in probe["streams"] if s["codec_type"]=="audio")
    assert a["channels"]==2 and abs(float(a["duration"])-float(v["duration"]))<.1
    for t in transitions:t["fx"]=evidence(t["effect_id"]);t["nearest_beat_seconds"]=nearest(b,t["start_frame"]/FPS)
    write(out/"FX_RENDER_RECEIPT.json",{"status":"TECHNICAL_REVISION_PASS_VISUAL_REVIEW_PENDING","commit":git("rev-parse","HEAD"),"run_id":os.environ["GITHUB_RUN_ID"],"frames":7708,"audio_sha256":sha(audio),"master_sha256":sha(master),"source_run":49015984901,"revision_baseline_run":49064449974,"reused_shots":48,"rerendered_shots":2,"natural_cuts":49,"beat_analysis_sha256":sha(WORK/"analysis"/"beat-this.json"),"beat_usage":"Revision 4 shot clock preserved; no distortion transitions","removed":REPLACE,"shots":receipts,"transitions":transitions,"creative_approval":False,"coastal_system":"American Empire coherent storm principles; fresh depth/SAM; independently advected original sky and moonlight; no rain","ltx_status":"3 technical passes; 0 visually admitted after all 27 frames reviewed: low-resolution geometry and identity drift","ltx_run":49069227309,"ltx_review":{"S031":"reject: face and background drift","S036":"reject: hands, instrument and figures deform","S043":"reject: progressive geometry collapse"},"recipe_inspiration":["RCP-FIRELIT-INTERIOR","RCP-RAINY-WATERFRONT (water only, no rain)","RCP-TRANSPARENT-HANDOFF (transition intent, not full stack)"],"registry_sha256":sha(REG)})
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
        rows=shots();out=WORK/"proof";selected=[rows[i-1] for i in [25,31,41,44,46,50]];render_rows(selected,out)
        clips=[(x["id"],out/(x["id"]+".review.mp4"),x["frames"]) for x in selected]
        render_picture(clips,{},width=W,height=H,fps=FPS,output=out/"coastal-night-to-dawn-proof.mp4")
    elif mode=="shard":
        g=int(sys.argv[2]);render_rows(shots()[g*5:g*5+5],WORK/"shard")
    elif mode=="final_patch":
        selected=[x for x in shots() if x["id"] in {"S025","S044"}]
        render_rows(selected,WORK/"final-patch")
    elif mode=="assemble":assemble()
    else:raise ValueError(mode)
