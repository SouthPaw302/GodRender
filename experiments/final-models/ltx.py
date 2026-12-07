from common import *
import numpy as np,cv2,openvino as ov,openvino_genai as genai
r={"status":"started","production_authority":"none","device":"CPU","variant":"LTX-Video original 2B INT8 OpenVINO conversion (not distilled, not LTX-2)"}
def main():
    src=Path("source-input/generated.png")
    if sha(src)!="f59faff12ba78d9488e6aaae273cc407d965ef9872e40640935cb88a5d1d4b65":raise RuntimeError("Source SHA mismatch")
    r["source_sha256"]=sha(src)
    root=download("rahmanbazarov/LTX-Video-int8-ov",lambda fs:[n for n in fs if n.endswith((".xml",".bin",".json",".model",".txt",".md")) and not n.startswith(".")],8_000_000_000,r)
    assert "CPU" in ov.Core().available_devices
    r["status"]="loading";save(r)
    t=time.monotonic()
    pipe=genai.Image2VideoPipeline(str(root),"CPU",INFERENCE_NUM_THREADS=4,NUM_STREAMS=1)
    r["load_seconds"]=time.monotonic()-t;save(r)
    rgb=cv2.cvtColor(cv2.resize(cv2.imread(str(src)),(256,256),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2RGB)
    image=ov.Tensor(np.ascontiguousarray(rgb[None]))
    prompt="Ocean waves crash against the rocky shoreline, mist drifts slowly across the landscape, the lighthouse beacon rotates naturally, and the camera gently approaches the lighthouse. Preserve the original architecture, lighting and cinematic atmosphere."
    r.update(status="generating",prompt=prompt,frames_requested=9,width=256,height=256,steps=8,guidance_scale=3.0,seed=42,fps=8);save(r)
    t=time.monotonic()
    result=pipe.generate(image,prompt,height=256,width=256,num_frames=9,num_inference_steps=8,guidance_scale=3.0,frame_rate=8,generator=genai.CppStdGenerator(42))
    elapsed=time.monotonic()-t
    video=np.array(result.video.data)[0]
    if video.shape!=(9,256,256,3) or video.dtype!=np.uint8:raise RuntimeError("Unexpected video "+str(video.shape)+" "+str(video.dtype))
    delta=float(np.mean(np.abs(video[-1].astype(np.float32)-video[0])))
    if delta<.5:raise RuntimeError("Nearly static video")
    path=OUT/"ltx-lighthouse.mp4"
    with subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","256x256","-r","8","-i","-","-an","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",str(path)],stdin=subprocess.PIPE) as p:
        p.stdin.write(np.ascontiguousarray(video).tobytes());p.stdin.close()
        if p.wait():raise RuntimeError("Encoding failed")
    meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries","stream=width,height,nb_read_frames,r_frame_rate","-of","json",str(path)]))["streams"][0]
    if int(meta["nb_read_frames"])!=9 or meta["r_frame_rate"]!="8/1":raise RuntimeError("Invalid decoded timing")
    for i in [0,4,8]:cv2.imwrite(str(OUT/f"frame-{i:02}.png"),cv2.cvtColor(video[i],cv2.COLOR_RGB2BGR))
    r.update(status="technical_pass",inference_seconds=elapsed,first_last_mae=delta,first_frame_source_mae=float(np.mean(np.abs(video[0].astype(np.float32)-rgb))),video_sha256=sha(path),decoded=meta)
    save(r);print(json.dumps(r,indent=2))
if __name__=="__main__":guarded(r,main)
