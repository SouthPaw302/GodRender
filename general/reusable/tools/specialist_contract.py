"""Shared manifest and receipt checks for authorized CPU specialist jobs."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath

REGISTRY = Path(__file__).resolve().parents[1] / "intelligence" / "SPECIALIST_REGISTRY.json"
JOB_SCHEMA = "godrender.specialist-job.v1"
RECEIPT_SCHEMA = "godrender.specialist-receipt.v1"
MAX_AUDIO_BYTES = 32 * 1024**2
MAX_RESULT_BYTES = 1024**2
OUTPUTS = ("subtitles.srt", "transcript.json")
IMAGE_LIMIT = 4 * 1024**2
IMAGE_OUTPUTS = {"depth-anything": "depth.png", "sam2": "mask.png"}
MOTION_PROVIDER = "wan-cpu"
MOTION_OUTPUT = "motion.mp4"
FLUX_PROVIDER = "flux-cpu"
FLUX_OUTPUT = "generated.png"
GENERATION_PROVIDERS = {MOTION_PROVIDER: "generated_continuation", FLUX_PROVIDER: "generated_stills"}
GENERATION_FIELDS = ("shot_id", "generation_request_id", "prompt", "seed")
FLUX_MEDIA = {"width": 512, "height": 512, "format": "PNG", "mode": "RGB"}
STILL_PROVIDERS = {*IMAGE_OUTPUTS, MOTION_PROVIDER}
AUDIO_PROVIDERS = {"qwen-tts": "narration", "ace-step": "score"}
AUDIO_FIELDS = {"qwen-tts": ("language",), "ace-step": ("bpm", "keyscale")}
AUDIO_OUTPUT = "stem.wav"


def catalog():
    data = json.loads(REGISTRY.read_bytes())
    if data.get("schema") != "godrender.specialist-registry.v1":
        raise ValueError("unknown specialist registry schema")
    return data["providers"]


def provider(provider_id):
    return next(row for row in catalog() if row["id"] == provider_id)


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def project_path(project, path, suffixes):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", project):
        raise ValueError("invalid project ID")
    if not isinstance(path, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+", path):
        raise ValueError("invalid project path")
    parts = PurePosixPath(path)
    if (parts.parts[:2] != ("projects", project) or len(parts.parts) < 3
            or ".." in parts.parts or parts.suffix.lower() not in suffixes):
        raise ValueError("path must be under the selected project")
    return parts.as_posix()


def manifest(data, project, provider_id="whisper-cpu"):
    if provider_id not in {*STILL_PROVIDERS, *AUDIO_PROVIDERS, FLUX_PROVIDER, "whisper-cpu"}:
        raise ValueError("provider has no registered specialist worker")
    if (not isinstance(data, dict) or data.get("schema") != JOB_SCHEMA
            or data.get("project_id") != project or data.get("provider") != provider_id
            or data.get("public_input_and_outputs_approved") is not True):
        raise ValueError("project manifest must match the provider and approve public input and outputs")
    source = data.get("source")
    if not isinstance(source, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(source.get("sha256", ""))):
        raise ValueError("source must declare its SHA-256")
    suffixes = {".png", ".jpg", ".jpeg"} if provider_id in STILL_PROVIDERS else {".wav", ".mp3", ".m4a", ".flac"}
    if provider_id in AUDIO_PROVIDERS:
        suffixes = {".txt"}
        if provider_id == "qwen-tts" and data.get("language") not in ("English","Spanish"):
            raise ValueError("Qwen pilot requires the tested English or Spanish preset")
        if provider_id == "ace-step" and (type(data.get("bpm")) is not int or not 60<=data["bpm"]<=130
                or not re.fullmatch(r"[A-G][#b]? (major|minor)", str(data.get("keyscale","")))):
            raise ValueError("ACE-Step requires a tempo of 60–130 BPM and an explicit major or minor key")
    if provider_id == FLUX_PROVIDER:
        suffixes = {".txt"}
    if provider_id in GENERATION_PROVIDERS:
        if (not re.fullmatch(r"[a-f0-9]{12}", str(data.get("generation_request_id", "")))
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(data.get("shot_id", "")))
                or not isinstance(data.get("prompt"), str) or not 0 < len(data["prompt"].strip()) <= 500
                or type(data.get("seed")) is not int or not 0 <= data["seed"] <= 2**31-1):
            raise ValueError("generated media requires a native generation request, shot, prompt and bounded seed")
    if provider_id == "sam2":
        box = data.get("box_xyxy")
        if (not isinstance(box, list) or len(box) != 4 or any(type(n) is not int or n < 0 for n in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            raise ValueError("SAM requires a pixel-space box [left, top, right, bottom]")
    return project_path(project, source.get("path"), suffixes), source["sha256"]


def require_opt_in(order, provider_id="whisper-cpu"):
    flags = order.get("optional_specialists") if isinstance(order, dict) else None
    if not isinstance(flags, list) or provider_id not in flags:
        raise PermissionError(f"the project Operating Order must explicitly opt into {provider_id}")


def result_files(provider_id):
    if provider_id == FLUX_PROVIDER:
        return {FLUX_OUTPUT: IMAGE_LIMIT}
    if provider_id == MOTION_PROVIDER:
        return {MOTION_OUTPUT:16*1024**2}
    if provider_id in AUDIO_PROVIDERS:
        return {AUDIO_OUTPUT:8*1024**2}
    if provider_id in IMAGE_OUTPUTS:
        return {IMAGE_OUTPUTS[provider_id]: IMAGE_LIMIT}
    return dict.fromkeys(OUTPUTS, MAX_RESULT_BYTES)


def verify_receipt(receipt, request, directory):
    expected = {
        "schema": RECEIPT_SCHEMA, "status": "technical_pass", "creative_status": "needs_review",
        "request_id": request["request_id"], "project_id": request["project_id"],
        "provider": request["provider"], "source_commit": request["source_commit"],
        "source_sha256": request["source_sha256"], "run_id": request["run_id"],
        "model_revision": provider(request["provider"])["revision"],
    }
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise ValueError("specialist receipt does not match this exact request and runner")
    if request["provider"] in GENERATION_PROVIDERS:
        for key in GENERATION_FIELDS:
            if receipt.get(key) != request[key]:
                raise ValueError(f"generation receipt does not match request field {key}")
    if request["provider"] == FLUX_PROVIDER:
        locked = provider(FLUX_PROVIDER)
        if (receipt.get("engine_sha256") != locked["engine_sha256"]
                or receipt.get("components") != locked["components"]
                or receipt.get("media") != FLUX_MEDIA
                or receipt.get("steps") != 4 or receipt.get("device") != "CPU"):
            raise ValueError("FLUX receipt differs from the verified CPU checkpoint and profile")
    if request["provider"] in AUDIO_PROVIDERS:
        pid=request["provider"]
        if receipt.get("role") != AUDIO_PROVIDERS[pid] or any(receipt.get(key)!=request[key] for key in AUDIO_FIELDS[pid]):
            raise ValueError("audio receipt role or settings differ from the approved request")
    for name, limit in result_files(request["provider"]).items():
        path = directory / name
        if (not path.is_file() or not 0 < path.stat().st_size <= limit
                or sha(path) != receipt.get("outputs", {}).get(name)):
            raise ValueError(f"specialist output failed verification: {name}")
