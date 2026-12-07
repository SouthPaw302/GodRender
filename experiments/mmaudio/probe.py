"""CPU-only official MMAudio small variants; video-conditioned and text-only paired controls."""
import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

OUT=Path("mma-proof").resolve()
OUT.mkdir(exist_ok=True)
ROOT=Path(os.environ["RUNNER_TEMP"])/"MMAudio"
VAR=os.environ["MMA_VARIANT"]
assert VAR in {"small_16k","small_44k"}
SOURCE=Path("source-proof/native.mp4").resolve()
EXPECTED="e1eba854b2e71e69ba79add1e4d5a44c83e66a5e075a8bd0fc7a4c0e653adf59"
DURATION=2.56 # 64 sync frames at 25 fps, integer overlapping segments
PROMPT="Realistic ocean waves breaking against a rocky shoreline below a lighthouse, wind blowing over coastal rocks, natural distant surf and sea spray. Environmental sound only."
NEGATIVE="Music, singing, speech, narration, instruments, artificial electronic sounds"
RECEIPT=OUT/"receipt.json"
r={"schema":"godrender.experimental.mmaudio.v1","status":"started","variant":VAR,
   "engine_revision":os.environ["MMA_REVISION"],"device":"cpu","precision":"float32",
   "production_authority":"none","duration_requested":DURATION,"seed":42,"steps":12,
   "weights":[],"outputs":[]}
if RECEIPT.exists():r.update(json.loads(RECEIPT.read_text()))
def save():
    r["peak_rss_kib"]=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    RECEIPT.write_text(json.dumps(r,indent=2)+"\n")
def digest(p,algo="sha256"):
    with open(p,"rb") as f:return hashlib.file_digest(f,algo).hexdigest()
def run(cmd):
    subprocess.run(list(map(str,cmd)),check=True)
def prepare():
    import requests
    from huggingface_hub import HfApi,hf_hub_download
    from mmaudio.utils.download_utils import links
    if digest(SOURCE)!=EXPECTED:raise RuntimeError("Native source hash mismatch")
    r.update(source_sha256=EXPECTED,status="downloading")
    save()
    start=time.monotonic()
    if shutil.disk_usage(ROOT).free<9_000_000_000:raise RuntimeError("Insufficient disk")
    names=[f"mmaudio_{VAR}.pth","synchformer_state_dict.pth"]
    names+=["v1-16.pth","best_netG.pt"] if VAR=="small_16k" else ["v1-44.pth"]
    for item in links:
        name=item["name"]
        if name not in names:continue
        dest=ROOT/("weights" if name.startswith("mmaudio_") else "ext_weights")/name
        dest.parent.mkdir(exist_ok=True)
        if name.startswith("mmaudio_"):
            repo="hkchengrex/MMAudio"
            info=HfApi().model_info(repo,token=False)
            p=hf_hub_download(repo,"weights/"+name,revision=info.sha,token=False)
            shutil.copyfile(p,dest)
            revision=info.sha
        else:
            with requests.get(item["url"],stream=True,timeout=(30,120)) as res:
                res.raise_for_status()
                with dest.open("wb") as f:
                    for block in res.iter_content(1024*1024):f.write(block)
            revision="release-v0.1"
        if digest(dest,"md5")!=item["md5"]:raise RuntimeError("Upstream weight hash mismatch "+name)
        r["weights"].append({"name":name,"source":item["url"],"revision":revision,"bytes":dest.stat().st_size,"sha256":digest(dest)})
        save()
    # Prime official HF caches, verify actual snapshot revision, then enforce offline inference.
    repos=[("apple/DFN5B-CLIP-ViT-H-14-384","clip")]
    if VAR=="small_44k":repos.append(("nvidia/bigvgan_v2_44khz_128band_512x","vocoder"))
    for repo,kind in repos:
        info=HfApi().model_info(repo,files_metadata=True,token=False)
        files={x.rfilename:x.size for x in info.siblings}
        if kind=="clip":
            candidate=next((x for x in ["open_clip_model.safetensors","open_clip_pytorch_model.bin"] if x in files),None)
            if not candidate:raise RuntimeError("Missing OpenCLIP weights")
            selected=["open_clip_config.json",candidate]
        else:selected=["config.json","bigvgan_generator.pt"]
        for name in selected:
            if name not in files:raise RuntimeError("Missing model file "+name)
            p=Path(hf_hub_download(repo,name,revision="main",token=False))
            if p.parent.name!=info.sha:raise RuntimeError("Model revision changed during fetch")
            r["weights"].append({"name":name,"repo":repo,"revision":info.sha,"bytes":p.stat().st_size,"sha256":digest(p)})
            save()
    r.update(status="prepared",download_seconds=round(time.monotonic()-start,3))
    save()
def render():
    import numpy as np
    import soundfile as sf
    import torch
    from mmaudio.eval_utils import all_model_cfg,generate,load_video
    from mmaudio.model.flow_matching import FlowMatching
    from mmaudio.model.networks import get_my_mmaudio
    from mmaudio.model.utils.features_utils import FeaturesUtils
    assert not torch.cuda.is_available()
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    os.chdir(ROOT)
    model=all_model_cfg[VAR]
    seq=model.seq_cfg
    seq.duration=DURATION
    start=time.monotonic()
    r["status"]="loading";save()
    with torch.inference_mode():
        net=get_my_mmaudio(model.model_name).to("cpu",torch.float32).eval()
        net.load_weights(torch.load(model.model_path,map_location="cpu",weights_only=True))
        features=FeaturesUtils(tod_vae_ckpt=model.vae_path,synchformer_ckpt=model.synchformer_ckpt,
            enable_conditions=True,mode=model.mode,bigvgan_vocoder_ckpt=model.bigvgan_16k_path,
            need_vae_encoder=False).to("cpu",torch.float32).eval()
        net.update_seq_lengths(seq.latent_seq_len,seq.clip_seq_len,seq.sync_seq_len)
        r["load_seconds"]=round(time.monotonic()-start,3)
        video=load_video(SOURCE,DURATION,load_all_frames=False)
        if abs(video.duration_sec-DURATION)>0.001 or video.clip_frames.shape[0]!=seq.clip_seq_len or video.sync_frames.shape[0]!=64:
            raise RuntimeError(f"Unexpected input frame counts {video.clip_frames.shape} {video.sync_frames.shape} {video.duration_sec}")
        r["clip_frames"]=int(video.clip_frames.shape[0]);r["sync_frames"]=int(video.sync_frames.shape[0])
        for name,use_video in [("conditioned",True),("text-only",False)]:
            r["status"]=name;save()
            start=time.monotonic()
            rng=torch.Generator(device="cpu").manual_seed(42)
            fm=FlowMatching(min_sigma=0,inference_mode="euler",num_steps=12)
            a=generate(video.clip_frames.unsqueeze(0) if use_video else None,
                       video.sync_frames.unsqueeze(0) if use_video else None,[PROMPT],
                       negative_text=[NEGATIVE],feature_utils=features,net=net,fm=fm,rng=rng,
                       cfg_strength=4.5,clip_batch_size_multiplier=1,sync_batch_size_multiplier=1)
            elapsed=time.monotonic()-start
            wav=a.float().cpu().numpy().reshape(-1)
            sr=seq.sampling_rate
            duration=len(wav)/sr
            rms=float(np.sqrt(np.mean(wav*wav)))
            if not np.isfinite(wav).all() or not DURATION-.12<=duration<=DURATION+.12 or rms<.001:
                raise RuntimeError(f"Invalid audio {name} duration={duration} rms={rms}")
            path=OUT/(name+".wav")
            sf.write(path,wav,sr,subtype="PCM_16")
            mp3=OUT/(name+".mp3")
            run(["ffmpeg","-v","error","-y","-i",path,"-codec:a","libmp3lame","-q:a","2",mp3])
            mp4=OUT/(name+".mp4")
            run(["ffmpeg","-v","error","-y","-i",SOURCE,"-i",path,"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-t",str(DURATION),mp4])
            run(["ffmpeg","-v","error","-i",mp4,"-f","null","-"])
            r["outputs"].append({"name":name,"video_conditioned":use_video,"duration_seconds":duration,
               "sample_rate":sr,"rms":rms,"peak":float(np.max(np.abs(wav))),
               "clipped_fraction":float(np.mean(np.abs(wav)>=1)),"inference_seconds":round(elapsed,3),
               "real_time_factor":round(elapsed/duration,3),"wav_sha256":digest(path),
               "mp3_sha256":digest(mp3),"mp4_sha256":digest(mp4)})
            save();print(json.dumps(r["outputs"][-1]),flush=True)
    if r["outputs"][0]["wav_sha256"]==r["outputs"][1]["wav_sha256"]:raise RuntimeError("Conditioning produced identical audio")
    r["status"]="technical_pass";save()
    print(json.dumps(r,indent=2),flush=True)
if __name__=="__main__":
    try:
        if sys.argv[1]=="prepare":prepare()
        elif sys.argv[1]=="render":render()
        else:raise ValueError("Invalid stage")
    except Exception as e:
        r.update(status="failed",error=f"{type(e).__name__}: {e}");save();raise
