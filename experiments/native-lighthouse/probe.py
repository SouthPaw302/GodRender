"""Experimental shot benchmark through the existing canonical GodRender FX executor."""
from pathlib import Path
import hashlib, json, subprocess, time
import cv2
import numpy as np
from general.reusable.fx_v2.executor import FXExecutor
from general.reusable.fx_v2.runtime import FXContext

OUT=Path("native-proof")
OUT.mkdir(exist_ok=True)
SRC=Path("source-proof/generated.png")
CONTROL=Path("source-proof/preview.mp4")
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
assert sha(SRC)=="f59faff12ba78d9488e6aaae273cc407d965ef9872e40640935cb88a5d1d4b65"
assert sha(CONTROL)=="3aed1b8ec77eed5952b006b1edbcc824d80257ea1cbc197e59f2ba8dbf02c033"
src=cv2.imread(str(SRC))
assert src is not None and src.shape==(512,512,3)
cv2.setNumThreads(4)
# Infer a candidate warm lantern center from source pixels; record it for review.
b,g,r=cv2.split(src.astype(np.float32))
warm=np.maximum(r-b,0)*np.maximum(r-80,0)
warm[int(512*.55):,:]=0
warm=cv2.GaussianBlur(warm,(0,0),4)
_,_,_,(lx,ly)=cv2.minMaxLoc(warm)
origin=(lx/512,ly/512)
# Authored bounded scene regions, not semantic segmentation. Avoid claiming physical waves or a rotating 3D beacon.
effects=[
    ("FX2-MOTION-003",{"roi":[0,.68,1,1],"strength":.5}),
    ("FX2-ATM-021",{}),
    ("FX2-LIGHT-002",{"origin":origin,"strength":.7}),
    ("FX2-CAMERA-023",{"zoom_start":1.0,"zoom_end":1.09,"center_start":[.5,.5],"center_end":[.5,.49],"easing":"smoothstep","zoom_cap":1.12}),
]
executor=FXExecutor(seed=302)
fps=24
frames=72
duration=3.0
deltas={eid:[] for eid,_ in effects}
first=None
prev=None
temporal=[]
start=time.monotonic()
cmd=["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","512x512","-r","24","-i","-","-an","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(OUT/"native.mp4")]
with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
    for i in range(frames):
        ctx=FXContext(t=i/fps,duration=duration,frame_index=i,fps=fps)
        frame=src.copy()
        for eid,params in effects:
            before=frame
            frame=executor.apply_frame(eid,frame,ctx,params=params)
            if frame.shape!=src.shape or frame.dtype!=np.uint8: raise RuntimeError("Invalid FX output: "+eid)
            deltas[eid].append(float(np.mean(cv2.absdiff(before,frame))))
        if first is None: first=frame.copy()
        if prev is not None: temporal.append(float(np.mean(cv2.absdiff(prev,frame))))
        prev=frame.copy()
        proc.stdin.write(frame.tobytes())
        if i in (0,36,71): cv2.imwrite(str(OUT/f"frame-{i:03d}.png"),frame)
    proc.stdin.close()
    if proc.wait()!=0: raise RuntimeError("Video encoding failed")
if any(max(d)<.001 for d in deltas.values()): raise RuntimeError("No-op FX: "+str({k:max(v) for k,v in deltas.items()}))
video=OUT/"native.mp4"
meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries","stream=width,height,nb_read_frames,r_frame_rate","-of","json",str(video)]))["streams"][0]
assert (meta["width"],meta["height"],int(meta["nb_read_frames"]))==(512,512,72)
assert max(temporal)>.01
receipt={"status":"technical_pass","production_authority":"none","engine":"general/reusable/fx_v2/executor.py","source_sha256":sha(SRC),"video_sha256":sha(video),"effects":[{"id":eid,"params":params,"max_pixel_delta":max(deltas[eid])} for eid,params in effects],"warm_light_origin":origin,"elapsed_seconds":round(time.monotonic()-start,3),"decoded":meta,"first_last_mae":float(np.mean(cv2.absdiff(first,prev))),"mean_adjacent_mae":float(np.mean(temporal))}
(OUT/"receipt.json").write_text(json.dumps(receipt,indent=2))
print(json.dumps(receipt,indent=2))
subprocess.run(["ffmpeg","-v","error","-y","-i",str(CONTROL),"-i",str(video),"-filter_complex","[0:v][1:v]hstack=inputs=2:shortest=1","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(OUT/"ffmpeg-vs-native.mp4")],check=True)
