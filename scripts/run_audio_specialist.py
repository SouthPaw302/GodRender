"""Produce verified audio stems from approved public text with the pinned CPU preset."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from general.reusable.tools.specialist_contract import (
    AUDIO_FIELDS, AUDIO_OUTPUT, AUDIO_PROVIDERS, QWEN_PROVIDERS, RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def audio_metadata(path, max_full_scale=0.0):
    import numpy as np

    with wave.open(str(path),"rb") as file:
        rate, channels, frames = file.getframerate(), file.getnchannels(), file.getnframes()
        if file.getsampwidth()!=2 or channels not in {1,2} or not 8000<=rate<=48000 or not 0.5<=frames/rate<=33:
            raise ValueError("audio stem is outside the PCM format and duration limits")
        raw=file.readframes(frames)
    audio=np.frombuffer(raw,dtype="<i2").astype(np.float64)/32768
    if len(audio)!=frames*channels:
        raise ValueError("audio stem is truncated")
    peak=float(np.abs(audio).max())
    rms=float(np.sqrt(np.mean(audio**2)))
    full_scale=float(np.mean(np.abs(audio)>=0.9999))
    if not math.isfinite(rms) or rms<0.001 or full_scale>max_full_scale:
        raise ValueError("audio stem is silent, clipped or invalid")
    return {"sample_rate":rate,"channels":channels,"frames":frames,
            "duration_seconds":round(frames/rate,6),"peak":round(peak,6),"rms":round(rms,6),
            **({"full_scale_fraction":round(full_scale,9)} if max_full_scale else {})}


def qwen(config, text, language, output):
    import numpy as np
    import torch
    import soundfile as sf
    from huggingface_hub import snapshot_download
    from qwen_tts import Qwen3TTSModel

    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    torch.manual_seed(42)
    np.random.seed(42)
    root=Path(snapshot_download(config["model"],revision=config["revision"],token=False,
                               allow_patterns=["*.json","*.safetensors","*.txt","*.model","*.tiktoken"]))
    for name,digest in config["components"].items():
        if sha(root/name)!=digest:
            raise ValueError(f"Qwen component failed verification: {name}")
    model=Qwen3TTSModel.from_pretrained(str(root),device_map="cpu",dtype=torch.float32,
                                       attn_implementation="sdpa",local_files_only=True)
    with torch.inference_mode():
        audio, rate=model.generate_custom_voice(text=text,language=language,speaker="Ryan",max_new_tokens=256)
    samples=np.asarray(audio[0],dtype=np.float32).reshape(-1)
    if rate!=24000 or not 0.5<=len(samples)/rate<=25 or not np.isfinite(samples).all():
        raise ValueError("Qwen output did not match the tested mono 24 kHz profile")
    if np.abs(samples).max()>=0.9999:
        raise ValueError("Qwen output clips before encoding")
    sf.write(output,samples,rate,subtype="PCM_16")


def score(config,text,settings,output):
    from huggingface_hub import hf_hub_download

    if os.environ.get("ACE_REVISION")!=config["engine_revision"]:
        raise ValueError("unverified ACE-Step CPU engine")
    temp_root=Path(os.environ["RUNNER_TEMP"])
    if shutil.disk_usage(temp_root).free<8_000_000_000:
        raise RuntimeError("insufficient disk for the pinned score components")
    with tempfile.TemporaryDirectory(dir=temp_root) as directory:
        temp=Path(directory)
        models=temp/"models"
        for name,digest in config["components"].items():
            file=Path(hf_hub_download(config["model"],name,revision=config["revision"],local_dir=models,token=False))
            if sha(file)!=digest:
                raise ValueError(f"ACE-Step component failed verification: {name}")
        request=temp/"request.json"
        request.write_text(json.dumps({
            "lm_model":"acestep-5Hz-lm-0.6B-Q8_0.gguf","synth_model":"acestep-v15-turbo-Q5_K_M.gguf",
            "caption":text,"lyrics":"[Instrumental]","duration":30,**settings,
            "timesignature":"4","vocal_language":"unknown","inference_steps":8,"guidance_scale":1.0,
            "shift":3.0,"seed":42,"lm_seed":42,"output_format":"wav16",
        }),encoding="utf-8")
        binaries=Path(os.environ["ACE_BIN"])
        def run(binary,path,limit):
            subprocess.run([str(binaries/binary),"--models",str(models),"--request",str(path),"--device","CPU"],
                           cwd=temp,timeout=limit,check=True)
        run("ace-lm",request,600)
        planned=temp/"request0.json"
        enriched=json.loads(planned.read_bytes())
        if (not enriched.get("audio_codes") or enriched.get("lyrics")!="[Instrumental]"
                or abs(float(enriched.get("duration",0))-30)>0.01):
            raise ValueError("ACE-Step did not preserve the instrumental score request")
        run("ace-synth",planned,1500)
        outputs=list(temp.glob("*.wav"))
        if len(outputs)!=1:
            raise ValueError("ACE-Step did not produce one score stem")
        # The two benchmark scores had isolated full-scale samples. Keep that evidence
        # and leave headroom before the workprint mixes this distinct audio stem.
        info=audio_metadata(outputs[0],max_full_scale=0.0001)
        if info["sample_rate"]!=48000 or info["channels"]!=2 or not 27<=info["duration_seconds"]<=33:
            raise ValueError("ACE-Step output is outside the tested stereo score profile")
        subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(outputs[0]),"-af","volume=-3dB",
                        "-c:a","pcm_s16le",str(output)],check=True,timeout=30)
        return {"raw_wav_sha256":sha(outputs[0]),"raw_audio":info,"candidate_gain_db":-3}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--provider",choices=AUDIO_PROVIDERS,required=True)
    for key in ("project","manifest","request","out"):
        parser.add_argument("--"+key,required=True)
    args=parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{32}",args.request):
        raise ValueError("invalid specialist request")
    data=json.loads(Path(project_path(args.project,args.manifest,{".json"})).read_bytes())
    source_path,digest=manifest(data,args.project,args.provider)
    source=Path(source_path).resolve(strict=True)
    project=Path("projects",args.project).resolve(strict=True)
    if project not in source.parents or not 0<source.stat().st_size<=4096 or sha(source)!=digest:
        raise ValueError("source text failed path, size or hash verification")
    text=source.read_text(encoding="utf-8").strip()
    text_limit=240 if args.provider in QWEN_PROVIDERS else 500
    if not 1<=len(text)<=text_limit or any(ord(char)<32 and not char.isspace() for char in text):
        raise ValueError("audio source exceeds the approved provider text limits")
    config=provider(args.provider)
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=False)
    stem=out/AUDIO_OUTPUT
    settings={key:data[key] for key in AUDIO_FIELDS[args.provider]}
    if args.provider in QWEN_PROVIDERS:
        qwen(config,text,settings["language"],stem)
        details={"preset_speaker":"Ryan"}
    else:
        details=score(config,text,settings,stem)
    media=audio_metadata(stem)
    receipt={"schema":RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
             "project_id":args.project,"provider":args.provider,"request_id":args.request,"role":AUDIO_PROVIDERS[args.provider],
             "source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
             "source_sha256":digest,"model_revision":config["revision"],**settings,
             "media":media,"outputs":{AUDIO_OUTPUT:sha(stem)},**details}
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
