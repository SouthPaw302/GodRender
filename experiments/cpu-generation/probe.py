"""Bounded standalone CPU inference probe. Not production authorization."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import resource
import shutil
import subprocess
import sys
import time

MODEL = "rupeshs/flux3-image-klein-int4-ov"
ENGINE_REF = "10ed947f16cd35479a1d202be4e1309e243fd767"
PROMPT = ("Cinematic establishing shot of a deserted lighthouse on a rocky coast at "
          "blue hour, ocean mist, warm light in the lantern room, realistic textures, "
          "wide composition, no text, no people.")
OUT = Path("cpu-proof")
OUT.mkdir(exist_ok=True)
receipt = {"schema": "godrender.experimental.cpu-proof.v1", "model": MODEL,
           "engine_revision": ENGINE_REF, "prompt": PROMPT, "seed": 42,
           "width": 512, "height": 512, "steps": 4, "device": "CPU",
           "production_authority": "none", "status": "started",
           "platform": platform.platform(), "cpu_count": os.cpu_count()}

def save():
    receipt["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (OUT / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")

def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def main():
    from huggingface_hub import HfApi, snapshot_download
    import numpy as np
    from PIL import Image
    import openvino
    receipt["openvino"] = openvino.__version__
    receipt["cpu_info"] = subprocess.check_output(["lscpu"], text=True)
    receipt["memory_info"] = Path("/proc/meminfo").read_text().splitlines()[:3]
    api = HfApi()
    info = api.model_info(MODEL, files_metadata=True, token=False)
    revision = info.sha
    if not revision or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("Cannot resolve immutable upstream model revision")
    if info.gated or info.private:
        raise RuntimeError("Model access requires separate authorization")
    patterns = ("text_encoder/", "transformer/", "vae_decoder/", "vae_encoder/", "tokenizer/")
    files = [f for f in info.siblings if f.rfilename == "flux3_ov.json"
             or f.rfilename.startswith(patterns)]
    if not files or any(f.size is None for f in files):
        raise RuntimeError("Missing model file metadata; refusing blind download")
    total = sum(f.size for f in files)
    free = shutil.disk_usage(Path(os.environ.get("HF_HOME", "."))).free
    receipt.update(model_revision=revision, model_bytes=total, disk_free_bytes=free,
                   model_files=[{"path": f.rfilename, "bytes": f.size} for f in files],
                   license=str(getattr(info.card_data, "license", None)))
    save()
    if total > 8_000_000_000 or free < total + 2_000_000_000:
        raise RuntimeError("Model exceeds bounded disk budget")
    start = time.monotonic()
    root = Path(snapshot_download(MODEL, revision=revision, token=False,
                                  allow_patterns=[f.rfilename for f in files],
                                  max_workers=2))
    receipt["download_seconds"] = round(time.monotonic() - start, 3)
    receipt["model_hashes"] = {f.rfilename: sha(root / f.rfilename) for f in files}
    engine = Path(os.environ["GODRENDER_PROBE_ENGINE"])
    receipt["engine_sha256"] = sha(engine)
    spec = importlib.util.spec_from_file_location("flux3_cpu_probe_engine", engine)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    start = time.monotonic()
    pipe = module.OVFlux3KleinPipeline.from_pretrained(
        root, device="CPU", compile=True,
        ov_config={"INFERENCE_NUM_THREADS": min(4, os.cpu_count() or 1)})
    receipt["compile_seconds"] = round(time.monotonic() - start, 3)
    save()
    start = time.monotonic()
    image = pipe(PROMPT, width=512, height=512, num_inference_steps=4, seed=42).images[0]
    receipt["generation_seconds"] = round(time.monotonic() - start, 3)
    image = image.convert("RGB")
    pixels = np.asarray(image)
    if image.size != (512, 512) or not np.isfinite(pixels).all() or pixels.std() < 5:
        raise RuntimeError("Invalid or nearly uniform image")
    path = OUT / "generated.png"
    image.save(path)
    with Image.open(path) as check:
        check.verify()
    receipt["image_sha256"] = sha(path)
    receipt["pixel_std"] = float(pixels.std())
    # Deterministic animation proof, NOT neural video or Godot rendering.
    video = OUT / "preview.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path),
                    "-vf", "scale=1024:1024,zoompan=z='min(zoom+0.001,1.12)':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=72:s=512x512:fps=24",
                    "-frames:v", "72", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(video)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-f", "null", "-"], check=True)
    receipt["video_sha256"] = sha(video)
    receipt["status"] = "technical_pass"
    save()
    print(json.dumps({k:v for k,v in receipt.items() if k not in {"model_files","model_hashes","cpu_info"}}, indent=2))

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        receipt.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        save()
        raise
