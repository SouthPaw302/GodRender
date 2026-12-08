"""Run the pinned CPU motion, restoration, and research audio profiles."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from general.reusable.tools import specialist_contract as contract
from scripts.run_audio_specialist import audio_metadata
from scripts.run_motion_specialist import motion_metadata


def weights(config):
    from huggingface_hub import snapshot_download

    components = config["components"]
    root = Path(snapshot_download(config["model"], revision=config["revision"], token=False,
                                  allow_patterns=list(components), max_workers=2))
    for name, expected in components.items():
        if contract.sha(root / name) != expected:
            raise ValueError(f"model component failed verification: {name}")
    return root


def download(url, expected, destination, limit):
    subprocess.run(["curl", "--fail", "--location", "--retry", "2", "--max-time", "300",
                    "--max-filesize", str(limit), url, "-o", str(destination)], check=True, timeout=930)
    if contract.sha(destination) != expected:
        raise ValueError(f"model component failed verification: {destination.name}")


def still(source):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(source) as image:
        if not 64 <= min(image.size) <= max(image.size) <= 1024:
            raise ValueError("source still must be 64–1024 pixels per side")
        return np.array(ImageOps.exif_transpose(image).convert("RGB"))


def encode(path, frames, width, height, fps):
    command = ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
               "-threads", "4", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        try:
            for frame in frames:
                encoder.stdin.write(frame.tobytes())
            encoder.stdin.close()
            if encoder.wait(timeout=120):
                raise RuntimeError("FFmpeg could not encode the specialist frames")
        finally:
            if encoder.poll() is None:
                encoder.kill()


def video_metadata(path):
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-show_entries",
        "stream=codec_type,width,height,avg_frame_rate,r_frame_rate,nb_read_frames,duration", "-of", "json", str(path)
    ], timeout=45))["streams"]
    if len(streams) != 1 or streams[0].get("codec_type") != "video":
        raise ValueError("expected a silent clip with exactly one video stream")
    row = streams[0]
    rate = row["r_frame_rate"]
    if rate != row["avg_frame_rate"] or rate not in {"8/1", "24/1", "48/1"}:
        raise ValueError("expected a supported constant frame rate")
    count, fps = int(row["nb_read_frames"]), int(rate.split("/")[0])
    duration = count / fps
    if abs(float(row["duration"]) - duration) > 0.001:
        raise ValueError("clip duration and decoded frame count disagree")
    return {"frames": count, "fps": fps, "width": row["width"], "height": row["height"],
            "duration_seconds": duration}


def ltx(config, source, request, output):
    import cv2
    import numpy as np
    import openvino as ov
    import openvino_genai as genai

    # The original 2B INT8 benchmark peaked above 14 GiB.
    memory = next(line for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:"))
    if int(memory.split()[1]) < 15 * 1024**2:
        raise RuntimeError("LTX requires at least 15 GiB of runner RAM")
    root = weights(config)
    cv2.setNumThreads(4)
    rgb = cv2.resize(still(source), (256, 256), interpolation=cv2.INTER_AREA)
    pipe = genai.Image2VideoPipeline(str(root), "CPU", INFERENCE_NUM_THREADS=4, NUM_STREAMS=1)
    result = pipe.generate(ov.Tensor(np.ascontiguousarray(rgb[None])), request["prompt"], height=256, width=256,
                           num_frames=9, num_inference_steps=8, guidance_scale=3.0, frame_rate=8,
                           generator=genai.CppStdGenerator(request["seed"]))
    video = np.asarray(result.video.data)[0]
    if video.shape != (9, 256, 256, 3) or video.dtype != np.uint8:
        raise ValueError("LTX output must match the tested short 8 fps profile")
    if np.abs(video[-1].astype(np.float32) - video[0]).mean() < 0.5:
        raise ValueError("LTX output is nearly static")
    encode(output, video, 256, 256, 8)
    return motion_metadata(output)


def rife(config, source, request, output):
    import numpy as np
    import onnxruntime as ort

    info = video_metadata(source)
    count, width, height = info["frames"], info["width"], info["height"]
    fps = request["target_fps"]
    if info["fps"] != 8 or not 2 <= count <= 25 or not all(64 <= n <= 512 and n % 2 == 0 for n in (width, height)):
        raise ValueError("RIFE requires 2–25 silent 8 fps frames of even dimensions up to 512 pixels")
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", str(source), "-f", "rawvideo",
                                   "-pix_fmt", "rgb24", "pipe:1"], timeout=60)
    decoded = np.frombuffer(raw, np.uint8).reshape(count, height, width, 3)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads, opts.inter_op_num_threads = 4, 1
    engine = ort.InferenceSession(str(weights(config) / "rife49.onnx"), sess_options=opts,
                                  providers=["CPUExecutionProvider"])
    factor = fps // 8

    def tensor(frame):
        padded = np.pad(frame, ((0, 512-height), (0, 512-width), (0, 0)), mode="edge")
        return np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32) / 255

    def frames():
        for left, right in zip(decoded[:-1], decoded[1:]):
            yield left
            a, b = tensor(left), tensor(right)
            for step in range(1, factor):
                result = engine.run(None, {"img0": a, "img1": b, "timestep": np.array([step/factor], np.float32)})[0]
                if result.shape != (1, 3, 512, 512) or not np.isfinite(result).all():
                    raise ValueError("RIFE returned an invalid intermediate frame")
                yield np.rint(result[0, :, :height, :width].transpose(1, 2, 0).clip(0, 1) * 255).astype(np.uint8)
        for _ in range(factor):
            yield decoded[-1]

    encode(output, frames(), width, height, fps)
    result = video_metadata(output)
    if result != (info | {"fps": fps, "frames": count*factor}):
        raise ValueError("RIFE changed source dimensions or duration")
    return result


def upscale_metadata(path):
    from PIL import Image

    with Image.open(path) as image:
        width, height = image.size
        if image.format != "PNG" or image.mode != "RGB" or not all(256 <= n <= 2048 and n % 4 == 0 for n in image.size):
            raise ValueError("invalid Real-ESRGAN output dimensions or format")
        image.load()
    return {"width": width, "height": height, "scale": 4, "format": "PNG", "mode": "RGB"}


def realesrgan(config, source, request, output):
    import numpy as np
    import torch
    from PIL import Image
    from spandrel import ModelLoader

    image = still(source)
    height, width = image.shape[:2]
    if max(width, height) > 512:
        raise ValueError("Real-ESRGAN x4 accepts stills up to 512 pixels per side")
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    weight = Path(os.environ["RUNNER_TEMP"]) / "RealESRGAN_x4plus.pth"
    download(config["url"], config["sha256"], weight, 100_000_000)
    model = ModelLoader(device="cpu").load_from_file(weight).eval()
    if model.scale != 4:
        raise ValueError("Real-ESRGAN checkpoint does not upscale by four")
    tile, halo = 128, 32
    pixels = np.empty((height*4, width*4, 3), np.uint8)
    with torch.inference_mode():
        for y in range(0, height, tile):
            for x in range(0, width, tile):
                y2, x2 = min(height, y+tile), min(width, x+tile)
                a, b, c, d = max(0, y-halo), max(0, x-halo), min(height, y2+halo), min(width, x2+halo)
                crop = image[a:c, b:d]
                tensor = torch.from_numpy(np.ascontiguousarray(crop.transpose(2, 0, 1)[None])).float() / 255
                result = model(tensor).cpu().numpy()[0].transpose(1, 2, 0)
                if result.shape != ((c-a)*4, (d-b)*4, 3) or not np.isfinite(result).all():
                    raise ValueError("Real-ESRGAN returned an invalid tile")
                center = result[(y-a)*4:(y2-a)*4, (x-b)*4:(x2-b)*4]
                pixels[y*4:y2*4, x*4:x2*4] = np.rint(center.clip(0, 1)*255).astype(np.uint8)
    Image.fromarray(pixels).save(output)
    return upscale_metadata(output)


def fish(config, source, request, output):
    text = source.read_text(encoding="utf-8").strip()
    if not 1 <= len(text) <= 240 or any(ord(char) < 32 and not char.isspace() for char in text):
        raise ValueError("Fish S2 requires 1–240 characters of approved dialogue")
    if os.environ.get("EXTRA_ENGINE_REVISION") != config["engine_revision"]:
        raise ValueError("unverified Fish CPU engine")
    root = weights(config)
    if not text.startswith("<|speaker:"):
        text = "<|speaker:0|>" + text
    raw = output.with_suffix(".raw.wav")
    subprocess.run([os.environ["FISH_CLI"], "-m", str(root/"s2-pro-Q8_0.gguf"), "-mm",
                    str(root/"mmproj-s2-pro-BF16.gguf"), "-p", text, "-n", "350", "-t", "4", "-ngl", "0",
                    "--seed", "42", "--output", str(raw)], check=True, timeout=900)
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(raw), "-af", "volume=-3dB",
                    "-c:a", "pcm_s16le", str(output)], check=True, timeout=30)
    raw.unlink()
    result = audio_metadata(output)
    if result["sample_rate"] != 44100 or result["duration_seconds"] > 20:
        raise ValueError("Fish output fell outside the tested 44.1 kHz dialogue profile")
    return result


def mmaudio(config, source, request, output):
    import numpy as np
    import soundfile as sf
    import torch
    from huggingface_hub import constants, hf_hub_download
    from huggingface_hub.utils import reset_sessions
    from mmaudio.eval_utils import all_model_cfg, generate, load_video
    from mmaudio.model.flow_matching import FlowMatching
    from mmaudio.model.networks import get_my_mmaudio
    from mmaudio.model.utils.features_utils import FeaturesUtils

    if os.environ.get("EXTRA_ENGINE_REVISION") != config["engine_revision"]:
        raise ValueError("unverified MMAudio CPU engine")
    duration = 2.56
    root = Path(os.environ["RUNNER_TEMP"]) / "MMAudio"
    for item in config["components"]:
        name = item["name"]
        if "repo" in item:
            blob = Path(hf_hub_download(item["repo"], name, revision=item["revision"], token=False))
            if contract.sha(blob) != item["sha256"]:
                raise ValueError(f"MMAudio auxiliary component failed verification: {name}")
            ref = blob.parents[2] / "refs" / "main"
            ref.parent.mkdir(exist_ok=True)
            ref.write_text(item["revision"], encoding="ascii")
            continue
        target = root / ("weights" if name.startswith("mmaudio_") else "ext_weights") / name
        target.parent.mkdir(exist_ok=True)
        if name.startswith("mmaudio_"):
            blob = Path(hf_hub_download(config["model"], "weights/"+name, revision=item["revision"], token=False))
            if contract.sha(blob) != item["sha256"]:
                raise ValueError("MMAudio network component failed verification")
            shutil.copyfile(blob, target)
        else:
            download(item["source"], item["sha256"], target, item["bytes"])
    constants.HF_HUB_OFFLINE = True
    os.environ["HF_HUB_OFFLINE"] = "1"
    reset_sessions()
    os.chdir(root)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    model = all_model_cfg[config["variant"]]
    seq = model.seq_cfg
    seq.duration = duration
    with torch.inference_mode():
        net = get_my_mmaudio(model.model_name).to("cpu", torch.float32).eval()
        net.load_weights(torch.load(model.model_path, map_location="cpu", weights_only=True))
        features = FeaturesUtils(tod_vae_ckpt=model.vae_path, synchformer_ckpt=model.synchformer_ckpt,
                                 enable_conditions=True, mode=model.mode, bigvgan_vocoder_ckpt=model.bigvgan_16k_path,
                                 need_vae_encoder=False).to("cpu", torch.float32).eval()
        net.update_seq_lengths(seq.latent_seq_len, seq.clip_seq_len, seq.sync_seq_len)
        clip, sync = None, None
        if request["conditioned"]:
            video = load_video(source, duration, load_all_frames=False)
            if abs(video.duration_sec-duration) > 0.001 or len(video.clip_frames) != seq.clip_seq_len or len(video.sync_frames) != 64:
                raise ValueError("MMAudio needs at least 2.56 seconds of decodable conditioning video")
            clip, sync = video.clip_frames.unsqueeze(0), video.sync_frames.unsqueeze(0)
        sound = generate(clip, sync, [request["prompt"]],
                         negative_text=["Music, singing, speech, narration, instruments, artificial electronic sounds"],
                         feature_utils=features, net=net, fm=FlowMatching(min_sigma=0, inference_mode="euler", num_steps=12),
                         rng=torch.Generator(device="cpu").manual_seed(42), cfg_strength=4.5,
                         clip_batch_size_multiplier=1, sync_batch_size_multiplier=1)
    wave = sound.float().cpu().numpy().reshape(-1)
    rate = seq.sampling_rate
    if rate != config["sample_rate"] or not 2.44 <= len(wave)/rate <= 2.68 or not np.isfinite(wave).all():
        raise ValueError("MMAudio output fell outside the tested short profile")
    sf.write(output, wave * np.float32(0.707946), rate, subtype="PCM_16")
    return audio_metadata(output)


WORKERS = {"ltx-cpu": ltx, "rife": rife, "real-esrgan": realesrgan, "fish-s2": fish} | dict.fromkeys(contract.MMAUDIO_PROVIDERS, mmaudio)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=WORKERS, required=True)
    for key in ("project", "manifest", "request", "out"):
        parser.add_argument("--"+key, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{32}", args.request):
        raise ValueError("invalid specialist request ID")
    spec = json.loads(Path(contract.project_path(args.project, args.manifest, {".json"})).read_bytes())
    path, digest = contract.manifest(spec, args.project, args.provider)
    source = Path(path).resolve(strict=True)
    project = Path("projects", args.project).resolve(strict=True)
    if project not in source.parents or not 0 < source.stat().st_size <= contract.source_limit(args.provider) or contract.sha(source) != digest:
        raise ValueError("input failed project, size or hash verification")
    config = contract.provider(args.provider)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    output = out / next(iter(contract.result_files(args.provider)))
    media = WORKERS[args.provider](config, source, spec, output)
    receipt = {"schema": contract.RECEIPT_SCHEMA, "status": "technical_pass", "creative_status": "needs_review",
               "request_id": args.request, "project_id": args.project, "provider": args.provider,
               "source_commit": os.environ["GITHUB_SHA"], "run_id": int(os.environ["GITHUB_RUN_ID"]),
               "model_revision": config["revision"], "source_sha256": digest, "media": media,
               "outputs": {output.name: contract.sha(output)}}
    if args.provider in contract.GENERATION_PROVIDERS:
        receipt.update({key: spec[key] for key in contract.GENERATION_FIELDS})
    if args.provider in contract.RESEARCH_AUDIO:
        receipt.update({key: spec[key] for key in contract.AUDIO_FIELDS[args.provider]})
        receipt.update(role=contract.RESEARCH_AUDIO[args.provider], usage="noncommercial_evaluation")
    if args.provider == "rife":
        receipt["target_fps"] = spec["target_fps"]
    contract.verify_receipt(receipt, receipt, out)
    (out/"receipt.json").write_text(json.dumps(receipt, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
