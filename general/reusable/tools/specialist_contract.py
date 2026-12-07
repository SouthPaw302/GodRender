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


def manifest(data, project):
    if (not isinstance(data, dict) or data.get("schema") != JOB_SCHEMA
            or data.get("project_id") != project or data.get("provider") != "whisper-cpu"
            or data.get("public_input_and_outputs_approved") is not True):
        raise ValueError("Whisper requires a project manifest with explicit approval for public input and outputs")
    source = data.get("source")
    if not isinstance(source, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(source.get("sha256", ""))):
        raise ValueError("source must declare its SHA-256")
    return project_path(project, source.get("path"), {".wav", ".mp3", ".m4a", ".flac"}), source["sha256"]


def require_opt_in(order):
    flags = order.get("optional_specialists") if isinstance(order, dict) else None
    if not isinstance(flags, list) or "whisper-cpu" not in flags:
        raise PermissionError("the project Operating Order must explicitly opt into whisper-cpu")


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
    for name in OUTPUTS:
        path = directory / name
        if (not path.is_file() or not 0 < path.stat().st_size <= MAX_RESULT_BYTES
                or sha(path) != receipt.get("outputs", {}).get(name)):
            raise ValueError(f"specialist output failed verification: {name}")
