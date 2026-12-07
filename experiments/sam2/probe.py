"""Prompted/automatic SAM 2.1 masks and existing GodRender effects on verified lighthouse/depth."""
import hashlib, importlib.util, json, math, os, resource, subprocess, sys, time
from pathlib import Path
import cv2
import numpy as np

OUT=Path("sam-proof")
OUT.mkdir(exist_ok=True)
SRC=Path("source-proof/generated.png")
DEPTH=Path("depth-input/learned-depth.npy")
SOURCE_SHA="f59faff12ba78d9488e6aaae273cc407d965ef9872e40640935cb88a5d1d4b65"
DEPTH_SHA="8a65b40f80c9919261cb0191ff6e395d5cc78f8337d24822e4fa808f708cab9f"
REPO="facebook/sam2.1-hiera-tiny"
CKPT="sam2.1_hiera_tiny.pt"
RPATH=OUT/"receipt.json"
N=72
FPS=24
r={"schema":"godrender.experimental.sam2.v1","status":"started","production_authority":"none",
   "source_sha256":SOURCE_SHA,"depth_sha256":DEPTH_SHA,"model":REPO,
   "engine_revision":os.environ["SAM_REVISION"],"device":"CPU","precision":"float32",
   "threads":4,"prompts":{},"videos":[]}
if RPATH.exists():r.update(json.loads(RPATH.read_text()))
def save():RPATH.write_text(json.dumps(r,indent=2)+"\n")
def sha(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def inputs():
    if sha(SRC)!=SOURCE_SHA or sha(DEPTH)!=DEPTH_SHA:raise RuntimeError("Source provenance mismatch")
    image=cv2.imread(str(SRC))
    depth=np.load(DEPTH,allow_pickle=False)
    if image is None or image.shape!=(512,512,3) or depth.shape!=(512,512) or not np.isfinite(depth).all() or depth.min()<0 or depth.max()>1:
        raise RuntimeError("Invalid source or depth")
    return image,depth
def write_mask(name,m):
    if not cv2.imwrite(str(OUT/(name+".png")),m.astype(np.uint8)*255):raise RuntimeError("Mask write failed")
def iou(a,b):
    return float((a&b).sum()/max(1,(a|b).sum()))
def segment():
    import torch
    from huggingface_hub import HfApi,hf_hub_download
    from sam2.build_sam import build_sam2
    from sam2.sam2_image_predictor import SAM2ImagePredictor
    from sam2.automatic_mask_generator import SAM2AutomaticMaskGenerator
    image,depth=inputs()
    rgb=cv2.cvtColor(image,cv2.COLOR_BGR2RGB)
    assert torch.version.cuda is None and not torch.cuda.is_available()
    torch.set_num_threads(4);torch.set_num_interop_threads(1)
    info=HfApi().model_info(REPO,files_metadata=True,token=False)
    files={x.rfilename:x.size for x in info.siblings}
    if info.private or info.gated or CKPT not in files or not 100_000_000<files[CKPT]<250_000_000:raise RuntimeError("Unexpected public checkpoint")
    r.update(status="downloading",model_revision=info.sha,model_bytes=files[CKPT]);save()
    start=time.monotonic()
    ckpt=Path(hf_hub_download(REPO,CKPT,revision=info.sha,token=False))
    r["download_seconds"]=round(time.monotonic()-start,4)
    r["checkpoint_sha256"]=sha(ckpt)
    start=time.monotonic()
    model=build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml",str(ckpt),device="cpu",apply_postprocessing=False)
    r["load_seconds"]=round(time.monotonic()-start,4)
    predictor=SAM2ImagePredictor(model,max_hole_area=0,max_sprinkle_area=0)
    start=time.monotonic()
    with torch.inference_mode():predictor.set_image(rgb)
    r["image_embedding_seconds"]=round(time.monotonic()-start,4)
    # Manually authored prompts from inspection of the exact original image, not automatic semantic labels.
    prompts={
      "tower":({"points":[[310,100],[310,222],[350,310],[190,200],[430,200],[310,430]],"labels":[1,1,1,0,0,0],"box":[215,32,418,388]},.015,.4),
      "ocean":({"points":[[65,288],[128,302],[30,380],[65,180],[175,355],[310,245]],"labels":[1,1,1,0,0,0]},.015,.6)
    }
    selected={}
    for name,(p,lo,hi) in prompts.items():
        pts=np.array(p["points"],dtype=np.float32);labels=np.array(p["labels"],dtype=np.int32)
        start=time.monotonic()
        with torch.inference_mode():
            masks,scores,_=predictor.predict(point_coords=pts,point_labels=labels,
                box=np.array(p["box"],dtype=np.float32) if "box" in p else None,multimask_output=True)
        dt=time.monotonic()-start
        candidates=[]
        for j,m in enumerate(masks):
            m=np.asarray(m,dtype=bool)
            area=float(m.mean());correct=int(sum(bool(m[y,x])==bool(l) for (x,y),l in zip(p["points"],p["labels"])))
            candidates.append((correct,float(scores[j]),j,area))
            write_mask(f"{name}-candidate-{j}",m)
        eligible=[c for c in candidates if lo<=c[3]<=hi and c[0]>=len(labels)-1]
        if not eligible:raise RuntimeError(f"No plausible prompted {name} candidate: {candidates}")
        correct,score,j,area=max(eligible)
        m=np.asarray(masks[j],dtype=bool)
        selected[name]=m;write_mask(name,m)
        r["prompts"][name]={**p,"selected_index":j,"predicted_iou":score,"area_fraction":area,
           "prompt_consistency":correct,"prompt_count":len(labels),"seconds":round(dt,4),
           "relative_inverse_depth_median":float(np.median(depth[m])),"sha256":sha(OUT/(name+".png")),
           "candidates":[{"prompt_consistency":c[0],"predicted_iou":c[1],"index":c[2],"area_fraction":c[3]} for c in candidates]}
        save()
    r["status"]="automatic_segmentation";save()
    generator=SAM2AutomaticMaskGenerator(model,points_per_side=12,points_per_batch=4,
        pred_iou_thresh=.70,stability_score_thresh=.85,crop_n_layers=0,min_mask_region_area=0,
        output_mode="binary_mask")
    start=time.monotonic()
    with torch.inference_mode():anns=generator.generate(rgb)
    r["automatic_seconds"]=round(time.monotonic()-start,4)
    if not anns:raise RuntimeError("No automatic masks")
    anns=sorted(anns,key=lambda a:a["area"],reverse=True)
    auto_dir=OUT/"automatic";auto_dir.mkdir(exist_ok=True)
    overlay=image.copy();union=np.zeros(depth.shape,dtype=bool)
    rng=np.random.default_rng(302);records=[]
    for i,a in enumerate(anns):
        m=np.asarray(a["segmentation"],dtype=bool)
        union|=m
        cv2.imwrite(str(auto_dir/f"{i:03}.png"),m.astype(np.uint8)*255)
        color=rng.integers(55,245,3)
        overlay[m]=np.rint(.55*overlay[m]+.45*color).astype(np.uint8)
        records.append({k:a[k] for k in ["area","bbox","predicted_iou","stability_score","point_coords"]})
    cv2.imwrite(str(OUT/"automatic-overlay.jpg"),overlay)
    overlay=image.copy()
    for name,color in [("tower",(40,190,250)),("ocean",(210,180,30))]:
        m=selected[name]
        overlay[m]=np.rint(.5*overlay[m]+.5*np.array(color)).astype(np.uint8)
        contours,_=cv2.findContours(m.astype(np.uint8),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(overlay,contours,-1,color,1)
        for (x,y),l in zip(prompts[name][0]["points"],prompts[name][0]["labels"]):
            cv2.circle(overlay,(x,y),4,(0,255,0) if l else (0,0,255),-1)
    cv2.imwrite(str(OUT/"prompt-overlay.jpg"),overlay)
    r.update(status="masks_ready",automatic_mask_count=len(anns),automatic_union_fraction=float(union.mean()),
             automatic_best_overlap={n:max(iou(m,np.asarray(a["segmentation"],dtype=bool)) for a in anns) for n,m in selected.items()},
             automatic_masks=records,tower_ocean_overlap=iou(selected["tower"],selected["ocean"]),
             segmentation_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    save();print(json.dumps(r,indent=2),flush=True)
def render():
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    image,depth=inputs();cv2.setNumThreads(4)
    masks={}
    for n in ("tower","ocean"):
        p=OUT/(n+".png")
        if sha(p)!=r["prompts"][n]["sha256"]:raise RuntimeError("Mask hash mismatch")
        masks[n]=cv2.imread(str(p),cv2.IMREAD_GRAYSCALE)>127
    spec=importlib.util.spec_from_file_location("native_parallax",Path("general/reusable/depth-parallax-25d/depth_parallax_25d.py"))
    parallax=importlib.util.module_from_spec(spec);spec.loader.exec_module(parallax)
    tower=parallax.signed_distance_alpha(masks["tower"].astype(np.uint8)*255,4)
    sea=parallax.signed_distance_alpha(masks["ocean"].astype(np.uint8)*255,4)*(1-tower)
    # Hard interior is only used for leakage metrics, before camera resampling.
    core=cv2.erode(masks["tower"].astype(np.uint8),np.ones((11,11),np.uint8))>0
    sea_core=cv2.erode((masks["ocean"]&~masks["tower"]).astype(np.uint8),np.ones((11,11),np.uint8))>0
    if not core.any() or not sea_core.any():raise RuntimeError("Masks lack measurable interiors")
    # Existing approved water effect ROI broadened identically in both cases to test semantic masking.
    # Existing approved fog and depth warp remain unchanged.
    r["status"]="rendering";save()
    for name,masked in [("depth-only",False),("depth-plus-masks",True)]:
        exe=FXExecutor(seed=302)
        out=OUT/(name+".mp4")
        cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","512x512","-r",str(FPS),"-i","-","-an","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(out)]
        leak=[];water=[];fog_leak=[];temporal=[];prev=None
        start=time.monotonic()
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as p:
            for i in range(N):
                ctx=FXContext(t=i/FPS,duration=N/FPS,frame_index=i,fps=FPS)
                wet=exe.apply_frame("FX2-MOTION-003",image.copy(),ctx,params={"roi":[0,.48,1,1],"strength":.65})
                alpha=sea[...,None] if masked else 1.
                scene=np.rint(image.astype(np.float32)+(wet.astype(np.float32)-image)*alpha).clip(0,255).astype(np.uint8)
                delta=cv2.absdiff(scene,image)
                leak.append(float(delta[core].mean()));water.append(float(delta[sea_core].mean()))
                fog=exe.apply_frame("FX2-ATM-021",scene.copy(),ctx,params={})
                weight=.20+.75*(1-depth)
                if masked:weight=weight*(1-.85*tower)
                mist=np.rint(scene.astype(np.float32)+(fog.astype(np.float32)-scene)*weight[...,None]).clip(0,255).astype(np.uint8)
                fog_leak.append(float(cv2.absdiff(mist,scene)[core].mean()))
                a=math.tau*i/(N-1)
                frame=parallax.warp_depth(mist,depth,10*math.sin(a),3*math.sin(2*a),1.04)
                if prev is not None:temporal.append(float(cv2.absdiff(prev,frame).mean()))
                prev=frame
                p.stdin.write(frame.tobytes())
                if i in (0,18,36,54,71):cv2.imwrite(str(OUT/f"{name}-{i:03}.png"),frame)
            p.stdin.close()
            if p.wait():raise RuntimeError("Video encoder failed")
        meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries","stream=width,height,nb_read_frames,r_frame_rate","-of","json",str(out)]))["streams"][0]
        if (meta["width"],meta["height"],int(meta["nb_read_frames"]),meta["r_frame_rate"])!=(512,512,72,"24/1") or max(temporal)<.01 or max(water)<.001:
            raise RuntimeError("Invalid or no-op render")
        r["videos"].append({"name":name,"seconds":round(time.monotonic()-start,4),"decoded":meta,"sha256":sha(out),
            "mean_water_delta_tower_core":float(np.mean(leak)),"mean_water_delta_ocean_core":float(np.mean(water)),
            "mean_fog_delta_tower_core":float(np.mean(fog_leak)),"mean_adjacent_mae":float(np.mean(temporal))})
        save()
    base,masked=r["videos"]
    if masked["mean_water_delta_tower_core"]>.01 or masked["mean_fog_delta_tower_core"]>base["mean_fog_delta_tower_core"]+.01:
        raise RuntimeError("Subject masking leakage regression")
    rows=[]
    for i in (0,18,36,54,71):
        row=[]
        for n in ("depth-only","depth-plus-masks"):
            im=cv2.imread(str(OUT/f"{n}-{i:03}.png"))
            cv2.putText(im,n,(8,22),cv2.FONT_HERSHEY_SIMPLEX,.55,(255,255,255),1,cv2.LINE_AA);row.append(im)
        rows.append(cv2.hconcat(row))
    cv2.imwrite(str(OUT/"comparison-contact-sheet.jpg"),cv2.vconcat(rows))
    subprocess.run(["ffmpeg","-v","error","-y","-i",str(OUT/"depth-only.mp4"),"-i",str(OUT/"depth-plus-masks.mp4"),"-filter_complex","[0:v][1:v]hstack=inputs=2:shortest=1","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(OUT/"comparison.mp4")],check=True)
    r.update(status="technical_pass",render_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        comparison_sha256=sha(OUT/"comparison.mp4"),tower_core_pixels=int(core.sum()),ocean_core_pixels=int(sea_core.sum()))
    save();print(json.dumps(r,indent=2),flush=True)
if __name__=="__main__":
    try:
        if sys.argv[1]=="segment":segment()
        elif sys.argv[1]=="render":render()
        else:raise ValueError("Unknown stage")
    except Exception as e:
        r.update(status="failed",error=f"{type(e).__name__}: {e}");save();raise
