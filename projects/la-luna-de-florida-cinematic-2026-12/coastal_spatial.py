"""Fresh exact-source depth and subject sidecars using existing pinned GodRender specialists."""
import json,os
from pathlib import Path
import cv2
import numpy as np
import torch
from huggingface_hub import snapshot_download
from scripts.run_visual_specialist import depth_map,subject_mask
from general.reusable.tools.specialist_contract import provider,sha
_MODELS={}
def weights(pid):
    if pid not in _MODELS:
        cfg=provider(pid);names=list(cfg["components"])
        if pid=="depth-anything":names+=["config.json","preprocessor_config.json"]
        root=Path(snapshot_download(cfg["model"],revision=cfg["revision"],token=False,allow_patterns=names))
        for name,digest in cfg["components"].items():assert sha(root/name)==digest
        _MODELS[pid]=(cfg,root)
    return _MODELS[pid]
def prepare_inputs(source,sid,roi,box,day,media,root):
    torch.set_num_threads(2)
    frame=cv2.imread(str(source));assert frame is not None
    h,w=frame.shape[:2];scale=min(1,1024/max(h,w));size=(round(w*scale),round(h*scale))
    im=cv2.cvtColor(cv2.resize(frame,size,interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2RGB)
    dh,dw=im.shape[:2];base=media/(sid+"_spatial");base.mkdir(exist_ok=True)
    cfg,model=weights("depth-anything");d=depth_map(im,model)
    # Native Godot receives normalized 8-bit inverse depth, resampled to exact source coordinates.
    dp=base/"depth.png";assert cv2.imwrite(str(dp),cv2.resize((d/257).astype(np.uint8),(w,h),interpolation=cv2.INTER_LINEAR))
    models={"depth-anything":{"sha256":sha(dp),"model_revision":cfg["revision"]}}
    files={"source":source,"depth":dp}
    protect=np.zeros((h,w),np.float32)
    if box:
        cfg,model=weights("sam2")
        assert os.environ.get("SAM_REVISION")==cfg["engine_revision"]
        p=[box[0]*dw,box[1]*dh,box[2]*dw,box[3]*dh]
        m=subject_mask(im,model/next(iter(cfg["components"])),p)
        m=cv2.resize(m,(w,h),interpolation=cv2.INTER_NEAREST)
        m=cv2.dilate(m,np.ones((15,15),np.uint8));protect=cv2.GaussianBlur(m.astype(np.float32)/255,(0,0),5)
        sp=base/"subject.png";assert cv2.imwrite(str(sp),np.uint8(protect*255))
        files["subject"]=sp;models["sam2"]={"sha256":sha(sp),"model_revision":cfg["revision"]}
    # Authored region + source color + foreground protection; moon excluded from warp.
    x0,y0,x1,y1=roi;window=np.zeros((h,w),np.float32);window[round(y0*h):round(y1*h),round(x0*w):round(x1*w)]=1
    b,g,r=cv2.split(frame.astype(np.float32)/255)
    if day:
        color=np.clip((np.maximum(r,b)-g+.08)*5,0,1)
    else:
        color=np.clip((b-r+.02)*5,0,1)
    luma=.114*b+.587*g+.299*r
    # Only genuine sky color; protect bright moon disk and silhouettes.
    sky=window*color*(1-protect)*np.clip((luma-.035)*8,0,1)*np.clip((.92-luma)*10,0,1)
    sky=cv2.GaussianBlur(sky,(0,0),3)*(1-protect)
    wp=base/"window.png";assert cv2.imwrite(str(wp),np.uint8(np.clip(sky,0,1)*255));files["window"]=wp
    # Moonlight matte: bright existing cool pixels near sky; no invented moon.
    moon=window*np.clip((luma-.65)*5,0,1)*np.clip((b-r+.10)*8,0,1)*(1-protect) if not day else np.zeros_like(window)
    moon=cv2.GaussianBlur(moon,(0,0),12)
    lp=base/"lamp.png";assert cv2.imwrite(str(lp),np.uint8(np.clip(moon,0,1)*255));files["lamp"]=lp
    ap=base/"analysis.json";ap.write_text(json.dumps({"source_sha256":sha(source),"models":models,"inference_dimensions":[dw,dh],"source_dimensions":[w,h],"mask_kind":"authored sky/color, model subject protection; depth and SAM resampled to original source","sky_nonzero_fraction":float(np.mean(sky>.05)),"moon_nonzero_fraction":float(np.mean(moon>.05))},indent=2));files["analysis"]=ap
    return {role:{"path":path.relative_to(root).as_posix(),"sha256":sha(path)} for role,path in files.items()}
