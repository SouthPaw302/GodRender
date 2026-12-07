"""Original instrumental soundtrack experiment using native ACE-Step GGML, no remote inference."""
import hashlib
import json
import os
import re
import resource
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from huggingface_hub import HfApi, hf_hub_download

OUT=Path("ace-proof").resolve()
OUT.mkdir(exist_ok=True)
ROOT=Path(os.environ["RUNNER_TEMP"])
BIN=ROOT/"acestep"/"build"
MODELS=ROOT/"ace-models"
MODELS.mkdir(exist_ok=True)
SCORE=os.environ["SCORE"]
REPO="Serveurperso/ACE-Step-1.5-GGUF"
FILES=["acestep-5Hz-lm-0.6B-Q8_0.gguf","Qwen3-Embedding-0.6B-Q8_0.gguf",
       "acestep-v15-turbo-Q5_K_M.gguf","vae-BF16.gguf"]
PROMPTS={
 "cinematic":("Original cinematic orchestral instrumental film score for a lonely lighthouse above a stormy ocean at blue hour. Low cellos, restrained French horns, sparse felt piano, gradual string crescendo, deep soft timpani, melancholic but hopeful resolution. Natural orchestral acoustics, no singing, no spoken words.",72,"D minor"),
 "atmospheric":("Original atmospheric ambient instrumental underscore for a fog-covered rocky coastline at night. Slowly evolving warm analog pads, distant resonant piano, delicate glass harmonics, spacious reverb, subtle dark low-frequency drone, restrained dynamics, no percussion, no singing, no spoken words. Room for dialogue, immersive and mysterious.",60,"F minor")
}
caption,bpm,key=PROMPTS[SCORE]
receipt={"schema":"godrender.experimental.ace-step.v1","status":"started","score":SCORE,
         "engine_revision":os.environ["ACE_REVISION"],"device":"CPU","model_repo":REPO,
         "production_authority":"none","requested_seconds":30,"seed":42}
def save():
    receipt["peak_child_rss_kib"]=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    (OUT/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
def sha(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def stage(name,cmd,seconds):
    start=time.monotonic()
    receipt["status"]=name
    save()
    log=OUT/(name+".log")
    with log.open("w") as f:
        p=subprocess.run(["/usr/bin/time","-v",*map(str,cmd)],stdout=f,stderr=subprocess.STDOUT,
                         timeout=seconds,check=False)
    print(log.read_text()[-16000:],flush=True)
    receipt[name+"_seconds"]=round(time.monotonic()-start,3)
    receipt[name+"_exit_code"]=p.returncode
    save()
    if p.returncode:raise RuntimeError(f"{name} failed with {p.returncode}")
def main():
    info=HfApi().model_info(REPO,files_metadata=True,token=False)
    if info.private or info.gated or not re.fullmatch("[a-f0-9]{40}",info.sha or ""):
        raise RuntimeError("Public model revision unavailable")
    available={x.rfilename:x for x in info.siblings}
    total=sum(available[x].size for x in FILES)
    if total>5_000_000_000 or shutil.disk_usage(MODELS).free<total+3_000_000_000:
        raise RuntimeError("Model storage budget exceeded")
    receipt.update(model_revision=info.sha,model_bytes=total,weights=[])
    save()
    start=time.monotonic()
    for name in FILES:
        p=Path(hf_hub_download(REPO,name,revision=info.sha,local_dir=MODELS,token=False))
        if p.stat().st_size!=available[name].size:raise RuntimeError("Model file size mismatch")
        receipt["weights"].append({"file":name,"bytes":p.stat().st_size,"sha256":sha(p)})
        save()
    receipt["download_seconds"]=round(time.monotonic()-start,3)
    req={"lm_model":FILES[0],"synth_model":FILES[2],"caption":caption,"lyrics":"[Instrumental]",
         "duration":30,"bpm":bpm,"keyscale":key,"timesignature":"4","vocal_language":"unknown",
         "inference_steps":8,"guidance_scale":1.0,"shift":3.0,"seed":42,"lm_seed":42,"output_format":"wav16"}
    path=OUT/"request.json"
    path.write_text(json.dumps(req,indent=2)+"\n")
    stage("planning",[BIN/"ace-lm","--models",MODELS,"--request",path,"--device","CPU"],600)
    planned=OUT/"request0.json"
    if not planned.is_file():raise RuntimeError("No LM output request")
    enriched=json.loads(planned.read_text())
    if not enriched.get("audio_codes"):raise RuntimeError("No neural audio codes generated")
    if enriched.get("lyrics")!="[Instrumental]":raise RuntimeError("Instrumental request was modified")
    if abs(float(enriched.get("duration",0))-30)>0.01:raise RuntimeError("Duration request was modified")
    stage("synthesis",[BIN/"ace-synth","--models",MODELS,"--request",planned,"--device","CPU"],1500)
    generated=list(OUT.glob("*.wav"))
    if len(generated)!=1:raise RuntimeError(f"Expected one native WAV, got {generated}")
    wav=OUT/(SCORE+".wav")
    generated[0].rename(wav)
    a,sr=sf.read(wav,always_2d=True,dtype="float32")
    seconds=len(a)/sr
    rms=float(np.sqrt(np.mean(a*a)))
    peak=float(np.max(np.abs(a)))
    if sr!=48000 or a.shape[1]!=2 or not 27<=seconds<=33 or not np.isfinite(a).all() or rms<0.001:
        raise RuntimeError("Invalid, silent or incomplete native audio")
    mp3=OUT/(SCORE+".mp3")
    subprocess.run(["ffmpeg","-v","error","-y","-i",str(wav),"-codec:a","libmp3lame","-q:a","2",str(mp3)],check=True)
    subprocess.run(["ffmpeg","-v","error","-i",str(mp3),"-f","null","-"],check=True)
    receipt.update(status="technical_pass",actual_seconds=seconds,sample_rate=sr,channels=2,
                   rms=rms,peak=peak,clipped_fraction=float(np.mean(np.abs(a)>=0.9999)),
                   wav_sha256=sha(wav),mp3_sha256=sha(mp3),
                   real_time_factor=round((receipt["planning_seconds"]+receipt["synthesis_seconds"])/seconds,3))
    save()
    print(json.dumps(receipt,indent=2),flush=True)
if __name__=="__main__":
    try:main()
    except Exception as e:
        receipt.update(status="failed",error=f"{type(e).__name__}: {e}")
        save()
        raise
