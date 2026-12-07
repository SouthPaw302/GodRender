"""Experimental learned relative depth input to existing GodRender parallax and fog."""
import hashlib
import importlib.util
import json
import math
import os
import resource
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

OUT=Path("depth-proof")
OUT.mkdir(exist_ok=True)
SRC=Path("source-proof/generated.png")
EXPECTED="f59faff12ba78d9488e6aaae273cc407d965ef9872e40640935cb88a5d1d4b65"
REPO="depth-anything/Depth-Anything-V2-Small-hf"
RECEIPT=OUT/"receipt.json"
N=72
FPS=24
r={"schema":"godrender.experimental.depth.v1","status":"started","production_authority":"none","source_sha256":EXPECTED,
   "model":REPO,"device":"cpu","precision":"float32","threads":4,
   "depth_semantics":"relative inverse depth, higher=nearer; not metric geometry","videos":[]}
if RECEIPT.exists():r.update(json.loads(RECEIPT.read_text()))
def sha(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def save():
    RECEIPT.write_text(json.dumps(r,indent=2)+"\n")
def checked_image():
    if sha(SRC)!=EXPECTED:raise RuntimeError("Lighthouse source hash mismatch")
    a=cv2.imread(str(SRC))
    if a is None or a.shape!=(512,512,3):raise RuntimeError("Wrong source dimensions")
    return a
def normalize(a):
    lo,hi=np.percentile(a,[2,98])
    if not np.isfinite(a).all() or hi-lo<1e-6:raise RuntimeError("Invalid constant depth")
    return np.clip((a-lo)/(hi-lo),0,1).astype(np.float32)
def write_map(name,d):
    cv2.imwrite(str(OUT/(name+".png")),np.rint(d*65535).astype(np.uint16))
    cv2.imwrite(str(OUT/(name+"-color.png")),cv2.applyColorMap(np.rint(d*255).astype(np.uint8),cv2.COLORMAP_TURBO))
def infer():
    import torch
    from PIL import Image
    from huggingface_hub import HfApi,snapshot_download
    from transformers import AutoImageProcessor,AutoModelForDepthEstimation
    checked_image()
    assert torch.version.cuda is None and not torch.cuda.is_available()
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    info=HfApi().model_info(REPO,files_metadata=True,token=False)
    files={x.rfilename:x.size for x in info.siblings}
    names=["config.json","preprocessor_config.json","model.safetensors"]
    if info.private or info.gated or not all(n in files for n in names):raise RuntimeError("Public model files missing")
    total=sum(files[n] for n in names)
    if total>200_000_000:raise RuntimeError("Model download budget exceeded")
    r.update(status="downloading",model_revision=info.sha,model_bytes=total)
    save()
    start=time.monotonic()
    root=Path(snapshot_download(REPO,revision=info.sha,allow_patterns=names,token=False))
    r["download_seconds"]=round(time.monotonic()-start,3)
    r["weights_sha256"]=sha(root/"model.safetensors")
    start=time.monotonic()
    proc=AutoImageProcessor.from_pretrained(root,local_files_only=True,use_fast=False)
    model=AutoModelForDepthEstimation.from_pretrained(root,local_files_only=True).to("cpu").eval()
    r["load_seconds"]=round(time.monotonic()-start,3)
    image=Image.open(SRC).convert("RGB")
    inp=proc(images=image,return_tensors="pt")
    r["input_tensor_shape"]=list(inp["pixel_values"].shape)
    start=time.monotonic()
    with torch.inference_mode():pred=model(**inp).predicted_depth
    r["cold_inference_seconds"]=round(time.monotonic()-start,6)
    timings=[]
    with torch.inference_mode():
        for _ in range(3):
            start=time.monotonic()
            second=model(**inp).predicted_depth
            timings.append(time.monotonic()-start)
        diff=float((pred-second).abs().max())
        raw=torch.nn.functional.interpolate(pred.unsqueeze(1),size=(512,512),mode="bicubic",align_corners=False)[0,0].numpy()
    depth=normalize(raw)
    np.save(OUT/"raw-relative-depth.npy",raw)
    np.save(OUT/"learned-depth.npy",depth)
    write_map("learned-depth",depth)
    r.update(status="depth_ready",warm_inference_seconds=timings,warm_median_seconds=float(np.median(timings)),
             repeated_max_difference=diff,raw_min=float(raw.min()),raw_max=float(raw.max()),
             depth_percentiles=np.percentile(depth,[0,10,25,50,75,90,100]).tolist(),
             infer_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
             depth_sha256=sha(OUT/"learned-depth.npy"))
    save()
    print(json.dumps(r,indent=2))
def render():
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    src=checked_image()
    cv2.setNumThreads(4)
    if sha(OUT/"learned-depth.npy")!=r["depth_sha256"]:raise RuntimeError("Depth input hash mismatch")
    depth=np.load(OUT/"learned-depth.npy",allow_pickle=False)
    if depth.shape!=src.shape[:2] or not np.isfinite(depth).all():raise RuntimeError("Bad depth")
    spec=importlib.util.spec_from_file_location("native_parallax",Path("general/reusable/depth-parallax-25d/depth_parallax_25d.py"))
    parallax=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parallax)
    # Same native backward warp, same camera curve, change only input depth.
    heuristic=normalize(parallax.make_depth_field(src,horizon=.46))
    write_map("heuristic-depth",heuristic)
    modes=[("heuristic-uniform",heuristic,False),("learned-uniform",depth,False),("learned-depth-fog",depth,True)]
    r["status"]="rendering";save()
    for name,d,weighted in modes:
        exe=FXExecutor(seed=302)
        video=OUT/(name+".mp4")
        cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","512x512","-r",str(FPS),"-i","-","-an","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(video)]
        first=None;prev=None;adj=[];fog_delta=[];warp_delta=[]
        start=time.monotonic()
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as p:
            for i in range(N):
                t=i/FPS
                angle=math.tau*i/(N-1)
                dx=10*math.sin(angle);dy=3*math.sin(angle*2);zoom=1.04
                ctx=FXContext(t=t,duration=N/FPS,frame_index=i,fps=FPS)
                # Apply existing approved fog effect in scene space, then existing native warp.
                fog=exe.apply_frame("FX2-ATM-021",src.copy(),ctx,params={})
                if weighted:
                    # Preserve the exact fog RGB delta and modulate its opacity with estimated distance.
                    # Far: 0.95, near: 0.20. Same attenuation range every frame.
                    alpha=(.20+.75*(1-d))[...,None]
                else:
                    # Match the spatial mean of the learned weighting, not fog energy.
                    alpha=float(np.mean(.20+.75*(1-depth)))
                scene=np.rint(src.astype(np.float32)+(fog.astype(np.float32)-src.astype(np.float32))*alpha).clip(0,255).astype(np.uint8)
                frame=parallax.warp_depth(scene,d,dx,dy,zoom)
                fog_delta.append(float(np.mean(cv2.absdiff(scene,src))))
                warp_delta.append(float(np.mean(cv2.absdiff(frame,scene))))
                if first is None:first=frame.copy()
                if prev is not None:adj.append(float(np.mean(cv2.absdiff(prev,frame))))
                prev=frame
                p.stdin.write(frame.tobytes())
                if i in (0,18,36,54,71):cv2.imwrite(str(OUT/f"{name}-{i:03}.png"),frame)
            p.stdin.close()
            if p.wait():raise RuntimeError("FFmpeg failed")
        meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries","stream=width,height,nb_read_frames,r_frame_rate","-of","json",str(video)]))["streams"][0]
        if (meta["width"],meta["height"],int(meta["nb_read_frames"]),meta["r_frame_rate"])!=(512,512,72,"24/1") or max(adj)<.01 or max(fog_delta)<.001 or max(warp_delta)<.001:
            raise RuntimeError("Invalid render "+name)
        r["videos"].append({"name":name,"seconds":round(time.monotonic()-start,3),"decoded":meta,"sha256":sha(video),
             "mean_adjacent_mae":float(np.mean(adj)),"mean_fog_delta":float(np.mean(fog_delta)),"max_warp_delta":max(warp_delta)})
        save()
    diffs={}
    for a,b in [("heuristic-uniform","learned-uniform"),("learned-uniform","learned-depth-fog")]:
        values=[float(np.mean(cv2.absdiff(cv2.imread(str(OUT/f"{a}-{i:03}.png")),cv2.imread(str(OUT/f"{b}-{i:03}.png"))))) for i in (0,18,36,54,71)]
        diffs[a+" vs "+b]=values
        if max(values)<.01:raise RuntimeError("Comparison is a no-op")
    r["comparison_frame_mae"]=diffs
    rows=[]
    for i in (0,18,36,54,71):
        cells=[]
        for name,_,_ in modes:
            im=cv2.imread(str(OUT/f"{name}-{i:03}.png"))
            cv2.putText(im,name,(8,22),cv2.FONT_HERSHEY_SIMPLEX,.55,(255,255,255),1,cv2.LINE_AA)
            cells.append(im)
        rows.append(cv2.hconcat(cells))
    cv2.imwrite(str(OUT/"comparison-contact-sheet.jpg"),cv2.vconcat(rows))
    subprocess.run(["ffmpeg","-v","error","-y",*sum((["-i",str(OUT/(m[0]+".mp4"))] for m in modes),[]),"-filter_complex","[0:v][1:v][2:v]hstack=inputs=3:shortest=1","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(OUT/"comparison.mp4")],check=True)
    r.update(status="technical_pass",render_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
             renderer="existing depth-parallax-25d.warp_depth + FXExecutor FX2-ATM-021",
             comparison_sha256=sha(OUT/"comparison.mp4"))
    save();print(json.dumps(r,indent=2))
if __name__=="__main__":
    try:
        if sys.argv[1]=="infer":infer()
        elif sys.argv[1]=="render":render()
        else:raise ValueError("Unknown phase")
    except Exception as e:
        r.update(status="failed",error=f"{type(e).__name__}: {e}");save();raise
