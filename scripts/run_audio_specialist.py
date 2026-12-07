"""Produce verified audio stems from approved public text with the pinned CPU preset."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import wave
from pathlib import Path

from general.reusable.tools.specialist_contract import (
    AUDIO_OUTPUT, AUDIO_PROVIDERS, RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def audio_metadata(path):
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
    if not math.isfinite(rms) or rms<0.001 or peak>=0.9999:
        raise ValueError("audio stem is silent, clipped or invalid")
    return {"sample_rate":rate,"channels":channels,"frames":frames,
            "duration_seconds":round(frames/rate,6),"peak":round(peak,6),"rms":round(rms,6)}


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
    if not 1<=len(text)<=240 or any(ord(char)<32 and not char.isspace() for char in text):
        raise ValueError("narration requires one short line of approved text")
    config=provider(args.provider)
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=False)
    stem=out/AUDIO_OUTPUT
    qwen(config,text,data["language"],stem)
    media=audio_metadata(stem)
    receipt={"schema":RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
             "project_id":args.project,"provider":args.provider,"request_id":args.request,"role":AUDIO_PROVIDERS[args.provider],
             "source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
             "source_sha256":digest,"model_revision":config["revision"],"language":data["language"],
             "preset_speaker":"Ryan","media":media,"outputs":{AUDIO_OUTPUT:sha(stem)}}
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
