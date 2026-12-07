"""Real Wan CPU image-to-video technical probe; never production authority."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from huggingface_hub import HfApi, hf_hub_download
from PIL import Image, ImageChops, ImageStat

OUT = Path("wan-proof")
OUT.mkdir(exist_ok=True)
MODEL_DIR = Path(os.environ["WAN_MODEL_DIR"])
MODEL_DIR.mkdir(exist_ok=True)
COMPONENTS = [
    ("Kiijoku/Wan2.2-TI2V-5B-Turbo-GGUF", "Wan2_2-TI2V-5B-Turbo-Q4_K_S.gguf"),
    ("city96/umt5-xxl-encoder-gguf", "umt5-xxl-encoder-Q4_K_M.gguf"),
    ("Comfy-Org/Wan-2.2", "split_files/vae/wan2.2_vae.safetensors"),
]
PROMPT = ("Ocean waves crash against the rocky shoreline, mist drifts slowly across the "
          "landscape, the lighthouse beacon rotates naturally, and the camera gently "
          "approaches the lighthouse. Preserve the original architecture, lighting and cinematic atmosphere.")
receipt = {"schema": "godrender.experimental.wan-cpu.v1", "status": "started",
           "production_authority": "none", "prompt": PROMPT, "width": 256, "height": 256,
           "frames": 9, "steps": 4, "seed": 42, "fps": 8, "device": "CPU",
           "input_sha256": "f59faff12ba78d9488e6aaae273cc407d965ef9872e40640935cb88a5d1d4b65",
           "engine_revision": "da1c031c0b1b0d3c4ee1a8fdfaa124be8eb8c723"}
def save():
    (OUT / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")

def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def main():
    ref = OUT / "reference.png"
    if sha(ref) != receipt["input_sha256"]:
        raise RuntimeError("Reference SHA mismatch")
    with Image.open(ref) as im:
        im.convert("RGB").resize((256,256), Image.Resampling.LANCZOS).save(OUT / "condition.png")
    receipt["condition_sha256"] = sha(OUT / "condition.png")
    api = HfApi()
    files = []
    for repo, name in COMPONENTS:
        info = api.model_info(repo, files_metadata=True, token=False)
        if info.gated or info.private or not re.fullmatch(r"[a-f0-9]{40}", info.sha or ""):
            raise RuntimeError("Model unavailable or not pinnable: " + repo)
        item = next((x for x in info.siblings if x.rfilename == name), None)
        if item is None or item.size is None:
            raise RuntimeError("Missing file metadata: " + name)
        files.append(dict(repo=repo, file=name, revision=info.sha, bytes=item.size,
                          license=str(getattr(info.card_data,"license",None))))
    total = sum(f["bytes"] for f in files)
    receipt.update(components=files, download_bytes=total, disk_free_bytes=shutil.disk_usage(MODEL_DIR).free)
    save()
    if total > 9_000_000_000 or receipt["disk_free_bytes"] < total + 2_000_000_000:
        raise RuntimeError("Disk budget exceeded")
    start = time.monotonic()
    paths = []
    for item in files:
        path = Path(hf_hub_download(item["repo"], item["file"], revision=item["revision"],
                                    token=False, local_dir=MODEL_DIR))
        item["sha256"] = sha(path)
        paths.append(str(path))
        save()
    receipt["download_seconds"] = round(time.monotonic()-start,3)
    raw = OUT / "neural.mp4"
    args = [os.environ["WAN_CLI"], "-M", "vid_gen", "--diffusion-model", paths[0],
            "--t5xxl", paths[1], "--vae", paths[2], "-i", str(OUT/"condition.png"),
            "-p", PROMPT, "-W", "256", "-H", "256", "--steps", "4",
            "--cfg-scale", "1.0", "--sampling-method", "euler", "--flow-shift", "3.0",
            "--video-frames", "9", "--fps", "8", "-s", "42", "-t", "4",
            "--vae-tiling", "-v", "-o", str(raw)]
    receipt["command"] = args
    receipt["status"] = "inference_started"
    save()
    start = time.monotonic()
    subprocess.run(["/usr/bin/time","-v","-o",str(OUT/"inference-time.txt"),*args],check=True)
    receipt["inference_seconds"] = round(time.monotonic()-start,3)
    if not raw.is_file() or raw.stat().st_size == 0:
        raise RuntimeError("No neural MP4 emitted by engine")
    info = json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0",
                  "-show_entries","stream=width,height,nb_read_frames,r_frame_rate","-of","json",str(raw)]))
    stream = info["streams"][0]
    if (stream["width"],stream["height"]) != (256,256) or int(stream["nb_read_frames"]) != 9:
        raise RuntimeError("Unexpected decoded frame count or dimensions: "+str(stream))
    frames = OUT / "frames"
    frames.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg","-v","error","-y","-i",str(raw),str(frames/"%03d.png")],check=True)
    paths = sorted(frames.glob("*.png"))
    if len(paths) != 9:
        raise RuntimeError("Decoded frames missing")
    with Image.open(paths[0]) as a, Image.open(paths[-1]) as b:
        delta = sum(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b.convert("RGB"))).mean)/3
    if delta < 0.5:
        raise RuntimeError("Nearly static output")
    receipt.update(status="technical_pass", video_sha256=sha(raw), decoded=stream,
                   first_last_mean_abs_pixel_delta=delta, frame_hashes=[sha(p) for p in paths])
    save()
    print(json.dumps(receipt,indent=2))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        receipt.update(status="failed",error=f"{type(e).__name__}: {e}")
        save()
        raise
