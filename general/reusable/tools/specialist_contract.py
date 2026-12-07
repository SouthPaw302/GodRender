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
    if provider_id not in {*IMAGE_OUTPUTS, "whisper-cpu"}:
        raise ValueError("provider has no registered specialist worker")
    if (not isinstance(data, dict) or data.get("schema") != JOB_SCHEMA
            or data.get("project_id") != project or data.get("provider") != provider_id
            or data.get("public_input_and_outputs_approved") is not True):
        raise ValueError("project manifest must match the provider and approve public input and outputs")
    source = data.get("source")
    if not isinstance(source, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(source.get("sha256", ""))):
        raise ValueError("source must declare its SHA-256")
    suffixes = {".png", ".jpg", ".jpeg"} if provider_id in IMAGE_OUTPUTS else {".wav", ".mp3", ".m4a", ".flac"}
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
    for name, limit in result_files(request["provider"]).items():
        path = directory / name
        if (not path.is_file() or not 0 < path.stat().st_size <= limit
                or sha(path) != receipt.get("outputs", {}).get(name)):
            raise ValueError(f"specialist output failed verification: {name}")
