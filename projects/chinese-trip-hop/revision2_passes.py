#!/usr/bin/env python3
"""Revision 2, passes 2–5: real SAM2, masked native motion and environmental FX candidates."""
import argparse,hashlib,json,os,sys,subprocess,math,shutil
from pathlib import Path
import cv2,numpy as np
from revision2_depth import rows,sha,load,dump,save,mapped_shots,boot_engine
from PIL import Image,ImageSequence
from importlib import import_module
PIN="514ae9945498abca7c295a589694444abda76939"
W,H,FPS,N=960,540,24,72
# Source-specific box prompts reviewed against original artwork. Coordinates normalized.
C={2:[.19,.07,.64,.98],3:[.48,.20,.69,.97],7:[.18,.30,.36,.99],9:[.04,.12,.55,.99],10:[.01,.06,.49,.99],11:[.03,.12,.52,.99],13:[.0,.12,.48,.99],14:[.11,.06,.63,.99],16:[.02,.08,.61,.99],17:[.48,.08,.70,.91],19:[.27,.38,.52,.93],22:[.0,.04,.45,.99],28:[.16,.24,.50,.99],30:[.0,.07,.57,.99]}
T={7:[.59,.30,.80,.67],10:[.73,.45,.96,.73],26:[.74,.44,.88,.73],28:[.61,.37,.91,.68]}
WATER={6:[.12,.66,.61,.99],33:[.51,.72,.99,.99]}
FIRE={2:[.0,.30,.22,.90]}
LAMP={5:[.03,.25,.38,.74],12:[.00,.25,.40,.75],16:[.78,.34,.99,.89],23:[.06,.24,.30,.70],27:[.0,.25,.29,.65],29:[.03,.05,.30,.85],31:[.40,.23,.61,.77]}
SKY={3:[.37,.0,.99,.42],6:[.48,.0,.99,.42],7:[.40,.0,.99,.46],8:[.43,.0,.99,.47],9:[.50,.0,.99,.48],10:[.47,.0,.99,.48],11:[.48,.0,.99,.43],13:[.50,.0,.99,.42],14:[.55,.0,.99,.42],15:[.36,.0,.99,.45],17:[.0,.0,.99,.40],18:[.43,.0,.99,.46],19:[.40,.0,.99,.48],20:[.18,.0,.99,.51],21:[.42,.0,.99,.44],22:[.42,.0,.99,.44],23:[.40,.0,.99,.37],26:[.02,.0,.98,.44],28:[.45,.0,.99,.42],30:[.50,.0,.99,.46],32:[.05,.0,.99,.52],33:[.53,.0,.99,.37]}
VEG={8:[.48,.57,.99,.99],17:[.0,.50,.42,.99],19:[.0,.08,.23,.94],20:[.0,.22,.31,.99],21:[.0,.06,.30,.99],26:[.0,.03,.26,.42],32:[.0,.0,.20,.37]}
WINDOW={2:[.58,.02,.99,.72],5:[.37,.02,.98,.75],10:[.52,.02,.98,.75],12:[.48,.02,.98,.75],16:[.58,.0,.98,.73],27:[.37,.02,.99,.74],29:[.44,.02,.99,.79],31:[.66,.02,.99,.74]}
PROPS={5:[.01,.21,.40,.85],8:[.02,.28,.67,.98],12:[.0,.23,.43,.77],27:[.0,.64,.99,.99],29:[.12,.43,.49,.99],31:[.0,.27,.63,.86],33:[.0,.03,.55,.99]}
def num(aid):return int(aid.split("-")[1])
def prompts(n):
    return {k:v[n] for k,v in [("character",C),("train",T),("water",WATER),("fire",FIRE),("lamp",LAMP),("sky",SKY),("vegetation",VEG),("window",WINDOW),("foreground",PROPS)] if n in v}
def rect(b,w,h):
    x0,y0,x1,y1=b;return [int(x0*w),int(y0*h),min(w-1,round(x1*w)),min(h-1,round(y1*h))]
def folder_for(root,aid):return next(root.glob("*/"+aid))
def mask_at(folder,label,w=W,h=H):
    p=folder/(label+".png")
    if not p.exists():return np.zeros((h,w),np.uint8)
    return cv2.resize(cv2.imread(str(p),0),(w,h),interpolation=cv2.INTER_NEAREST)
def segmentation(a):
    boot_engine(a)
    import torch
    from huggingface_hub import snapshot_download
    from general.reusable.tools.specialist_contract import provider,require_opt_in
    from sam2.build_sam import build_sam2
    from sam2.sam2_image_predictor import SAM2ImagePredictor
    torch.set_num_threads(4);require_opt_in(load(a.order),"sam2")
    config=provider("sam2");assert os.environ["SAM_REVISION"]==config["engine_revision"]
    root=Path(snapshot_download(config["model"],revision=config["revision"],token=False,allow_patterns=list(config["components"])))
    assert {k:sha(root/k) for k in config["components"]}==config["components"]
    model=build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml",str(root/next(iter(config["components"]))),device="cpu",apply_postprocessing=False)
    predictor=SAM2ImagePredictor(model,max_hole_area=0,max_sprinkle_area=0)
    a.out.mkdir(parents=True,exist_ok=True)
    for i,row in enumerate(rows(a.source)):
        if i%8!=a.worker:continue
        aid=row["id"];n=num(aid);f=a.out/aid;f.mkdir()
        source=a.source/row["path"];assert sha(source)==row["sha256"]
        depthfolder=a.depth/aid;dr=load(depthfolder/"receipt.json");assert dr["source_sha256"]==row["sha256"] and sha(depthfolder/"depth.png")==dr["outputs"]["depth.png"]
        img=cv2.imread(str(source));h,w=img.shape[:2]
        scale=min(1,1024/max(h,w));iw,ih=round(w*scale),round(h*scale)
        bounded=cv2.resize(img,(iw,ih),interpolation=cv2.INTER_AREA)
        overlay=bounded.copy();masks={};rejected={}
        with torch.inference_mode():
            predictor.set_image(cv2.cvtColor(bounded,cv2.COLOR_BGR2RGB))
            for j,(label,box) in enumerate(prompts(n).items()):
                bb=rect(box,iw,ih);ms,ss,_=predictor.predict(box=np.array(bb,dtype=np.float32),multimask_output=True)
                # Candidate selection: score plus intersection with authored prompt, no fabricated semantic confidence.
                candidates=[]
                for score,mask in zip(ss,ms):
                    # SAM2 predict(return_logits=False) may expose binary masks as float32.
                    # Normalize once for statistics, PNG encoding and NumPy indexing.
                    mask=np.asarray(mask)
                    if not np.isfinite(mask).all() or not np.isfinite(score):continue
                    mask=mask>0.5
                    if not mask.any() or mask.all():continue
                    bx0,by0,bx1,by1=bb;inside=float(mask[by0:by1,bx0:bx1].sum())/float(mask.sum())
                    if inside>=.50:candidates.append((float(score),inside,mask))
                if not candidates:rejected[label]="No nontrivial mask with sufficient prompt intersection";continue
                score,inside,small=max(candidates,key=lambda q:q[0]*q[1])
                assert small.dtype==np.bool_ and small.shape==(ih,iw)
                mask=cv2.resize(small.astype(np.uint8)*255,(w,h),interpolation=cv2.INTER_NEAREST)
                frac=float(np.mean(mask>0))
                if not .0005<frac<.94:rejected[label]="Mask coverage outside candidate bounds";continue
                p=f/(label+".png");save(p,mask)
                masks[label]={"sha256":sha(p),"box_normalized":box,"box_inference":bb,"model_score":score,"prompt_intersection":inside,"pixel_fraction":frac,"semantic_review":"pending"}
                color=np.array([(37+61*j)%255,(210+29*j)%255,(90+83*j)%255],np.float32)
                overlay[small]=np.uint8(overlay[small]*.60+color*.40)
                cv2.rectangle(overlay,(bb[0],bb[1]),(bb[2],bb[3]),tuple(int(v) for v in color),1)
                cv2.putText(overlay,label,(bb[0],max(14,bb[1]+14)),cv2.FONT_HERSHEY_SIMPLEX,.48,(255,255,255),1,cv2.LINE_AA)
        save(f/"mask-preview.jpg",cv2.hconcat([cv2.resize(bounded,(480,270)),cv2.resize(overlay,(480,270))]))
        rec={"schema":"godrender.revision2.segmentation.v1","status":"CANDIDATES_RENDERED_VISUAL_REVIEW_PENDING","asset_id":aid,"shots":mapped_shots(aid),"source_sha256":row["sha256"],"depth_sha256":dr["outputs"]["depth.png"],"provider":"sam2","model":config["model"],"model_revision":config["revision"],"engine_revision":config["engine_revision"],"components":config["components"],"runtime_commit":PIN,"run_id":int(os.environ["GITHUB_RUN_ID"]),"masks":masks,"rejected":rejected,"preview_sha256":sha(f/"mask-preview.jpg"),"human_visual_approval":False}
        dump(f/"SEGMENTATION_PASS_RECEIPT.json",rec);print("SAM2 PASS",aid,list(masks),rejected,flush=True)
def video(p,frames):
    proc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-threads","2","-pix_fmt","yuv420p",str(p)],stdin=subprocess.PIPE)
    count=0
    try:
        for frame in frames:proc.stdin.write(np.ascontiguousarray(frame).tobytes());count+=1
    finally:proc.stdin.close()
    assert proc.wait()==0 and count==N
    data=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(p)]))
    assert int(data["streams"][0]["nb_read_frames"])==N
def motion(a):
    boot_engine(a)
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    ops=import_module("general.reusable.depth-parallax-25d.depth_parallax_25d")
    a.out.mkdir(parents=True,exist_ok=True)
    for i,row in enumerate(rows(a.source)):
        if i%8!=a.worker:continue
        aid=row["id"];n=num(aid);f=a.out/aid;f.mkdir()
        sf=a.masks/aid;sr=load(sf/"SEGMENTATION_PASS_RECEIPT.json")
        df=a.depth/aid;dr=load(df/"receipt.json")
        assert sr["source_sha256"]==dr["source_sha256"]==row["sha256"] and sha(a.source/row["path"])==row["sha256"]
        assert sha(df/"depth.png")==dr["outputs"]["depth.png"]
        for label,m in sr["masks"].items():assert sha(sf/(label+".png"))==m["sha256"]
        raw=cv2.imread(str(a.source/row["path"]));d=cv2.imread(str(df/"depth.png"),-1)
        if n==19:
            h,w=raw.shape[:2];cw=round(h*16/9);x=(w-cw)//2;raw=raw[:,x:x+cw];d=d[:,x:x+cw]
        img=cv2.resize(raw,(W,H));depth=cv2.resize(d,(W,H)).astype(np.float32)/65535
        def getmask(label):
            p=sf/(label+".png")
            if not p.exists():return np.zeros((H,W),np.uint8)
            m=cv2.imread(str(p),0)
            if n==19:
                h,w=m.shape;cw=round(h*16/9);x=(w-cw)//2;m=m[:,x:x+cw]
            return cv2.resize(m,(W,H),interpolation=cv2.INTER_NEAREST)
        char=getmask("character");train=getmask("train")
        protect=cv2.dilate(np.maximum(char,train),np.ones((9,9),np.uint8)).astype(np.float32)/255
        base={"asset_id":aid,"shots":mapped_shots(aid),"runtime_commit":PIN,"source_sha256":row["sha256"],"depth_sha256":dr["outputs"]["depth.png"],"mask_receipt_sha256":sha(sf/"SEGMENTATION_PASS_RECEIPT.json"),"human_visual_approval":False,"run_id":int(os.environ["GITHUB_RUN_ID"])}
        def ctx(i):return FXContext(t=i/FPS,duration=N/FPS,frame_index=i,fps=FPS,energy=.55,transient=.15)
        def write_pass(label,eligible,receipt,gen=None):
            p=f/(label+".mp4");q=f/(label.upper()+"_PASS_RECEIPT.json")
            if not eligible:dump(q,{**base,**receipt,"status":"NOT_APPLICABLE_OR_MASK_REJECTED"});return
            changed=[];last=[None]
            def measured():
                for im in gen():
                    if last[0] is not None:changed.append(float(np.mean(cv2.absdiff(im,last[0]))))
                    last[0]=im;yield im
            video(p,measured());assert max(changed)>0.001
            dump(q,{**base,**receipt,"status":"TECHNICAL_CANDIDATE_PASS_VISUAL_REVIEW_PENDING","output_sha256":sha(p),"frames":N,"mean_temporal_pixel_delta":float(np.mean(changed))})
        # Pass 3: actual native subject-region cloth/breathing deformation; not a generative face or blink.
        ledger=f/"character-ledger.json";fx=FXExecutor(seed=302,ledger_path=ledger,consumer="rev2_character")
        def character():
            alpha=ops.signed_distance_alpha(char,4)
            ys,xs=np.where(char>0);top,bottom=int(ys.min()),int(ys.max())
            # Protect face/head; motion is confined to lower character region.
            alpha[:top+round((bottom-top)*.34)]=0
            alpha=cv2.GaussianBlur(alpha,(0,0),3)[...,None]
            for k in range(N):
                moved=fx.apply_frame("FX2-MOTION-002",img,ctx(k),{"strength":1.0})
                yield np.uint8(np.clip(img*(1-alpha)+moved*alpha,0,255))
        write_pass("character_animation",n in C and char.any(),{"method":"native localized living flow, SAM2 masked lower-body/cloth","effect_ids":["FX2-MOTION-002"] if n in C and char.any() else [],"face_motion":"not attempted; protected","generated_motion":"separate Wan candidate jobs","mask_sha256":sr["masks"].get("character",{}).get("sha256")},character)
        # Pass 4: real layer travel with existing native inpaint and transform primitives.
        def train_motion():
            alpha=ops.signed_distance_alpha(train,4);bg=ops.inpaint_background(img,train)
            # Preserve the track perspective: modest movement towards the foreground, not whole-image pan.
            direction=-1 if n in (7,10,28) else 1
            for k in range(N):
                p=k/(N-1);z=1+.055*p;dx=direction*18*p;dy=5*p
                fg,m=ops.transform_plane(img,alpha,dx,dy,z);m=np.clip(m,0,1)[...,None]
                yield np.uint8(np.clip(fg*m+bg*(1-m),0,255))
        write_pass("train_animation",n in T and train.any(),{"method":"SAM2 train layer + native inpaint_background and transform_plane","mask_sha256":sr["masks"].get("train",{}).get("sha256"),"motion":"authored track-relative translation and expansion","wheel_rotation":"not independently verified","reflection":"separate environmental pass"},train_motion)
        # Pass 5: select only physically motivated existing approved FX.
        specs=[]
        def add(e,label,roi,strength,opacity):specs.append((e,label,roi,strength,opacity))
        if n in SKY:add("FX2-MOTION-002","sky",SKY[n],.90,.72);add("FX2-ATM-021","sky",SKY[n],.42,.30)
        if n in VEG:add("FX2-MOTION-022","vegetation",VEG[n],.60,.55)
        if n in WATER:add("FX2-MOTION-003","water",WATER[n],.95,.85);add("FX2-SURFACE-023","water",WATER[n],.60,.55);add("FX2-ATM-025","water",WATER[n],.45,.30)
        if n in FIRE:add("FX2-FIRE-001","fire",FIRE[n],.80,.80);add("FX2-FIRE-002","fire",FIRE[n],.55,.65);add("FX2-LIGHT-023","fire",FIRE[n],.55,.55)
        if n in LAMP:add("FX2-LIGHT-021","lamp",LAMP[n],.65,.50)
        if n in WINDOW:add("FX2-LIGHT-002","window",WINDOW[n],.55,.36)
        if n in (7,10,18,26,28,32):add("FX2-ATM-001","sky",SKY.get(n,[.5,.1,.99,.55]),.55,.42)
        if n in (19,20,21,22,26,32):add("FX2-LIGHT-027","sky",SKY[n],.48,.35);add("FX2-LIGHT-025","sky",SKY[n],.32,.25)
        if n==6:add("FX2-ATM-002","sky",[.53,.04,.99,.66],.54,.48)
        # Actual GIF encode/decode and composition, varied by source.
        gifs=[]
        if n in FIRE:gifs.append(("FX2-FIRE-002",FIRE[n],.45))
        if n==6:gifs.append(("FX2-ATM-002",[.53,.04,.99,.66],.32))
        if n in (7,18,28):gifs.append(("FX2-ATM-001",SKY[n],.30))
        elf=f/"environment-ledger.json";efx=FXExecutor(seed=302,ledger_path=elf,consumer="rev2_environment")
        layers=[];gifrecs=[]
        for e,b,opacity in gifs:
            seq=[]
            for k in range(36):
                z=efx.apply_frame(e,np.zeros((180,320,3),np.uint8),FXContext(t=k/12,duration=3,frame_index=k,fps=12,energy=.55,transient=.15),{"strength":.65})
                seq.append(Image.fromarray(cv2.cvtColor(np.uint8(z.astype(np.float32)*math.sin(math.pi*k/35)**.5),cv2.COLOR_BGR2RGB)))
            gp=f/(e+".gif");seq[0].save(gp,save_all=True,append_images=seq[1:],duration=83,loop=0,optimize=False)
            with Image.open(gp) as im:decoded=[cv2.cvtColor(np.array(q.convert("RGB")),cv2.COLOR_RGB2BGR) for q in ImageSequence.Iterator(im)]
            assert len(set(hashlib.sha256(x.tobytes()).hexdigest() for x in decoded))>10
            layers.append((e,b,opacity,decoded));gifrecs.append({"effect":e,"gif_sha256":sha(gp),"decoded_frames":len(decoded),"roi":b})
        actual={e:0 for e,*_ in specs};gif_changed={e:0 for e,*_ in layers}
        def environment():
            for k in range(N):
                frame=img.copy()
                for e,label,b,strength,opacity in specs:
                    x0,y0,x1,y1=rect(b,W,H);before=frame[y0:y1,x0:x1].copy();m=getmask(label)[y0:y1,x0:x1].astype(np.float32)/255
                    if m.max()==0:continue
                    m=cv2.GaussianBlur(m,(0,0),3)*(1-protect[y0:y1,x0:x1])
                    if label=="sky":m*=np.clip((.85-depth[y0:y1,x0:x1])/.35,0,1)
                    moved=efx.apply_frame(e,before,ctx(k),{"strength":strength,"roi":[0,0,1,1]})
                    alpha=(m*opacity)[...,None];after=np.uint8(np.clip(before*(1-alpha)+moved*alpha,0,255))
                    actual[e]+=int(np.any(after!=before));frame[y0:y1,x0:x1]=after
                for e,b,opacity,seq in layers:
                    x0,y0,x1,y1=rect(b,W,H);crop=frame[y0:y1,x0:x1];before=crop.copy()
                    m=(1-protect[y0:y1,x0:x1])[...,None];layer=cv2.resize(seq[(k//2)%len(seq)],(x1-x0,y1-y0)).astype(np.float32)/255
                    crop[:]=np.uint8(np.clip(255-(255-crop.astype(np.float32))*(1-layer*m*opacity),0,255));gif_changed[e]+=int(np.any(crop!=before))
                yield frame
        # Require actual eligible masks or a decoded layer, rather than count a no-op.
        specs=[s for s in specs if getmask(s[1]).any()]
        actual={e:0 for e,*_ in specs}
        er={"effects_selected":[{"id":e,"mask":l,"roi":b,"strength":s,"opacity":o} for e,l,b,s,o in specs],"fx_changed_frames":actual,"gif_layers":gifrecs,"gif_changed_frames":gif_changed,"recipe":"RCP-RAINY-WATERFRONT / RCP-FIRELIT-INTERIOR where applicable; protect subject and train; depth-limited sky"}
        # dictionary counters are populated by the generator before receipt serialization.
        write_pass("environmental_fx",bool(specs or layers),er,environment)
        if elf.exists():q=f/"ENVIRONMENTAL_FX_PASS_RECEIPT.json";r=load(q);r["execution_ledger_sha256"]=sha(elf);dump(q,r)
        print("REV2 MOTION/FX",aid,actual,gif_changed,flush=True)
def collect(a):
    a.out.mkdir(parents=True,exist_ok=True)
    names=["SEGMENTATION_PASS_RECEIPT","CHARACTER_ANIMATION_PASS_RECEIPT","TRAIN_ANIMATION_PASS_RECEIPT","ENVIRONMENTAL_FX_PASS_RECEIPT"]
    for name in names:
        receipts=[]
        for row in rows(a.source):
            aid=row["id"];root=a.masks if name==names[0] else a.shards
            f=folder_for(root,aid);r=load(f/(name+".json"));assert r["source_sha256"]==row["sha256"]
            if name==names[0]:
                for label,m in r["masks"].items():assert sha(f/(label+".png"))==m["sha256"]
            elif r.get("output_sha256"):
                p=f/(name.removesuffix("_PASS_RECEIPT").lower()+".mp4");assert sha(p)==r["output_sha256"]
            receipts.append(r)
        actual=[r for r in receipts if "output_sha256" in r or r.get("masks")]
        dump(a.out/(name+".json"),{"status":"TECHNICAL_CANDIDATES_VISUAL_REVIEW_PENDING","assets_with_actual_outputs":len(actual),"shot_placements":sum(len(r["shots"]) for r in actual),"receipts":receipts})
        print(name,len(actual),sum(len(r["shots"]) for r in actual),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["segmentation","motion","collect"]);p.add_argument("--engine",type=Path);p.add_argument("--source",type=Path,required=True);p.add_argument("--depth",type=Path);p.add_argument("--masks",type=Path);p.add_argument("--shards",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--order",type=Path);p.add_argument("--worker",type=int)
    a=p.parse_args();{"segmentation":segmentation,"motion":motion,"collect":collect}[a.mode](a)
