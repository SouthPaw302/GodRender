from common import *
import cv2,numpy as np,onnxruntime as ort
r={"status":"started","production_authority":"none","device":"CPUExecutionProvider","results":[]}
def decode(p):
    cap=cv2.VideoCapture(str(p));frames=[]
    while True:
        ok,frame=cap.read()
        if not ok:break
        frames.append(frame)
    cap.release()
    if not frames:raise RuntimeError("Empty video")
    return frames
def encode(path,frames,fps):
    h,w=frames[0].shape[:2]
    with subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s",f"{w}x{h}","-r",str(fps),"-i","-","-an","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(path)],stdin=subprocess.PIPE) as p:
        for f in frames:p.stdin.write(f.tobytes())
        p.stdin.close()
        if p.wait():raise RuntimeError("Encode failure")
def main():
    cv2.setNumThreads(4)
    wan=Path("wan-input/neural.mp4")
    native=Path("native-input/native.mp4")
    wr=json.loads(Path("wan-input/receipt.json").read_text())
    if sha(wan)!=wr["video_sha256"] or sha(native)!="e1eba854b2e71e69ba79add1e4d5a44c83e66a5e075a8bd0fc7a4c0e653adf59":raise RuntimeError("Input hash mismatch")
    root,m=model_files("edgetools/rife",["rife49.onnx"],300_000_000);r.update(m);save(r)
    opts=ort.SessionOptions();opts.intra_op_num_threads=4;opts.inter_op_num_threads=1
    start=time.monotonic()
    sess=ort.InferenceSession(str(root/"rife49.onnx"),sess_options=opts,providers=["CPUExecutionProvider"])
    r["load_seconds"]=time.monotonic()-start
    if sess.get_providers()!=["CPUExecutionProvider"]:raise RuntimeError("Unexpected execution provider")
    r["inputs"]=[{"name":x.name,"shape":x.shape,"type":x.type} for x in sess.get_inputs()]
    save(r)
    def interpolate(a,b,t):
        def inp(x):return np.ascontiguousarray(x[:,:,::-1].transpose(2,0,1)[None],dtype=np.float32)/255.
        y=sess.run(None,{"img0":inp(a),"img1":inp(b),"timestep":np.array([t],np.float32)})[0]
        if y.shape!=(1,3,512,512) or not np.isfinite(y).all():raise RuntimeError("Bad RIFE output")
        return np.rint(y[0].transpose(1,2,0)[:,:,::-1].clip(0,1)*255).astype(np.uint8)
    orig=decode(native);wframes=decode(wan)
    if len(orig)!=72 or len(wframes)!=25 or any(x.shape!=(512,512,3) for x in orig+wframes):raise RuntimeError("Unexpected source frame shape/count")
    r["source_hashes"]={"wan":sha(wan),"native":sha(native)}
    for label,frames in [("wan",wframes),("native-decimated",orig[::3])]:
        base=OUT/(label+"-8fps.mp4");encode(base,frames,8)
        cache={}
        for fps in [24,48]:
            factor=fps//8;target=len(frames)*factor
            start=time.monotonic();out=[];inferences=0;infer_seconds=0.
            for i in range(len(frames)-1):
                out.append(frames[i])
                for j in range(1,factor):
                    key=(i,j*6//factor)
                    if key not in cache:
                        t=time.monotonic();cache[key]=interpolate(frames[i],frames[i+1],j/factor)
                        infer_seconds+=time.monotonic()-t;inferences+=1
                    out.append(cache[key])
            out.extend([frames[-1]]*factor)
            rp=OUT/f"{label}-rife-{fps}.mp4";encode(rp,out,fps)
            rife_wall=time.monotonic()-start
            fp=OUT/f"{label}-ffmpeg-{fps}.mp4"
            start=time.monotonic()
            # Two padded source frames allow minterpolate lookahead, then trim to the exact original duration.
            run(["ffmpeg","-v","error","-y","-filter_threads","4","-i",base,"-vf",f"tpad=stop_mode=clone:stop_duration=0.5,minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir","-frames:v",str(target),"-an","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",fp])
            ffwall=time.monotonic()-start
            for path in [rp,fp]:
                meta=ffmeta(path)
                if int(meta["nb_read_frames"])!=target or meta["r_frame_rate"]!=f"{fps}/1":raise RuntimeError("Bad output timing "+str(path))
            result={"source":label,"fps":fps,"frames":target,"rife_wall_seconds":rife_wall,"new_inferences":inferences,"new_inference_seconds":infer_seconds,"ffmpeg_wall_seconds":ffwall,"rife_sha256":sha(rp),"ffmpeg_sha256":sha(fp),"tail_hold_frames":factor-1}
            if label=="native-decimated" and fps==24:
                # Held-out true native frames; evaluate encoded output identically, excluding originals/tail.
                indices=[i for i in range(69) if i%3]
                for name,seq in [("rife",decode(rp)),("ffmpeg",decode(fp))]:
                    mse=float(np.mean([np.mean((seq[i].astype(np.float32)-orig[i])**2) for i in indices]))
                    result[name+"_heldout_psnr_db"]=float(10*np.log10(255**2/max(mse,1e-12)))
                result["heldout_frames"]=len(indices)
            r["results"].append(result);save(r);print(json.dumps(result),flush=True)
            run(["ffmpeg","-v","error","-y","-i",rp,"-i",fp,"-filter_complex","[0:v][1:v]hstack=inputs=2:shortest=1","-c:v","libx264","-crf","18",OUT/f"{label}-comparison-{fps}.mp4"])
    r["status"]="technical_pass";save(r);print(json.dumps(r,indent=2))
if __name__=="__main__":guarded(r,main)
