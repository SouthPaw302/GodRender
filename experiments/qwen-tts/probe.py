"""Bounded CPU-only TTS benchmark. No production integration, remote synthesis or voice cloning."""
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
import torch
from huggingface_hub import HfApi, snapshot_download
from qwen_tts import Qwen3TTSModel

OUT = Path("tts-proof")
OUT.mkdir(exist_ok=True)
SIZE = os.environ["MODEL_SIZE"]
assert SIZE in {"0.6B", "1.7B"}
REPO = f"Qwen/Qwen3-TTS-12Hz-{SIZE}-CustomVoice"
# Identical texts on both sizes. Same sentence/voice/seed for the instruction comparison.
LINE_EN = "The light is still burning. Someone must be out there."
LINE_ES = "La luz sigue encendida. Debe de haber alguien allí."
CASES = [
    ("english-narration", "English", "Ryan", "At dusk, the lighthouse stood watch over the restless ocean.", ""),
    ("spanish-narration", "Spanish", "Ryan", "Al caer la noche, el faro vigilaba el océano inquieto.", ""),
    ("english-neutral", "English", "Ryan", LINE_EN, ""),
    ("spanish-neutral", "Spanish", "Ryan", LINE_ES, ""),
]
if SIZE == "1.7B":
    CASES += [
        ("english-urgent", "English", "Ryan", LINE_EN, "Speak with urgent fear, quietly at first, then with rising intensity."),
        ("english-relieved", "English", "Ryan", LINE_EN, "Speak gently with audible relief and a warm, hopeful tone."),
        ("spanish-urgent", "Spanish", "Ryan", LINE_ES, "Habla con miedo y urgencia, con una intensidad creciente."),
        ("spanish-relieved", "Spanish", "Ryan", LINE_ES, "Habla con alivio, calidez y esperanza, con una pronunciación clara."),
        ("dialogue-reply", "English", "Aiden", "I see it too. We are not alone.", "Speak in a hushed, astonished voice."),
    ]
receipt = {"schema":"godrender.experimental.qwen-tts.v1","status":"started",
           "model":REPO,"device":"cpu","dtype":"float32","threads":4,
           "production_authority":"none","seed":42,"clips":[]}
def save():
    receipt["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (OUT/"receipt.json").write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+"\n")
def sha(p):
    with open(p,"rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def main():
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    assert not torch.cuda.is_available()
    info=HfApi().model_info(REPO,files_metadata=True,token=False)
    if info.private or info.gated or not re.fullmatch(r"[a-f0-9]{40}",info.sha or ""):
        raise RuntimeError("Public pinned model unavailable")
    allowed=[x for x in info.siblings if x.rfilename.endswith((".json",".safetensors",".txt",".model",".tiktoken"))]
    if not any(x.rfilename=="speech_tokenizer/model.safetensors" for x in allowed):
        raise RuntimeError("Model speech tokenizer missing")
    if not allowed or any(x.size is None for x in allowed): raise RuntimeError("Missing model sizes")
    total=sum(x.size for x in allowed)
    cache=Path(os.environ["HF_HOME"]);cache.mkdir(parents=True,exist_ok=True)
    receipt.update(model_revision=info.sha,model_bytes=total,license=str(getattr(info.card_data,"license",None)))
    save()
    if total>7_000_000_000 or shutil.disk_usage(cache).free<total+3_000_000_000:
        raise RuntimeError("Download budget exceeded")
    start=time.monotonic()
    root=Path(snapshot_download(REPO,revision=info.sha,allow_patterns=[x.rfilename for x in allowed],token=False))
    receipt["download_seconds"]=round(time.monotonic()-start,3)
    receipt["weights"]=[{"file":x.rfilename,"bytes":x.size,"sha256":sha(root/x.rfilename)} for x in allowed if x.rfilename.endswith(".safetensors")]
    save()
    os.environ["HF_HUB_OFFLINE"]="1"
    start=time.monotonic()
    model=Qwen3TTSModel.from_pretrained(str(root),device_map="cpu",dtype=torch.float32,
                                      attn_implementation="sdpa",local_files_only=True)
    receipt["load_seconds"]=round(time.monotonic()-start,3)
    receipt["status"]="synthesizing"
    save()
    for name,lang,speaker,text,instruct in CASES:
        torch.manual_seed(42)
        np.random.seed(42)
        start=time.monotonic()
        with torch.inference_mode():
            wavs,sr=model.generate_custom_voice(text=text,language=lang,speaker=speaker,
                                                 instruct=instruct or None,max_new_tokens=256)
        elapsed=time.monotonic()-start
        a=np.asarray(wavs[0],dtype=np.float32).reshape(-1)
        if not np.isfinite(a).all() or not 0.5<=len(a)/sr<=25 or sr!=24000:
            raise RuntimeError("Invalid audio shape/rate/duration: "+name)
        rms=float(np.sqrt(np.mean(a*a)))
        peak=float(np.max(np.abs(a)))
        if rms<.001 or peak<.01 or peak>1.1:
            raise RuntimeError("Silent or invalid audio: "+name)
        path=OUT/(name+".wav")
        sf.write(path,a,sr,subtype="PCM_16")
        decoded,actual_sr=sf.read(path)
        if len(decoded)!=len(a) or actual_sr!=sr: raise RuntimeError("WAV verification failed")
        mp3=OUT/(name+".mp3")
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(path),"-codec:a","libmp3lame","-q:a","2",str(mp3)],check=True)
        receipt["clips"].append({"name":name,"language":lang,"speaker":speaker,"text":text,
              "instruct":instruct,"duration_seconds":round(len(a)/sr,3),"sample_rate":sr,
              "inference_seconds":round(elapsed,3),"real_time_factor":round(elapsed/(len(a)/sr),3),
              "rms":rms,"peak":peak,"clipped_fraction":float(np.mean(np.abs(a)>=1)),
              "wav_sha256":sha(path),"mp3_sha256":sha(mp3)})
        save()
        print(json.dumps(receipt["clips"][-1],ensure_ascii=False),flush=True)
    receipt["status"]="technical_pass"
    save()
    print(json.dumps(receipt,indent=2,ensure_ascii=False))
if __name__=="__main__":
    try: main()
    except Exception as e:
        receipt.update(status="failed",error=f"{type(e).__name__}: {e}")
        save()
        raise
