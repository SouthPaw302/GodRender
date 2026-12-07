"""Transcribe bounded, authorized audio using the benchmarked Whisper checkpoint."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
from pathlib import Path

from general.reusable.tools.specialist_contract import (
    MAX_AUDIO_BYTES, OUTPUTS, RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def stamp(seconds):
    total_ms = round(seconds * 1000)
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    sec, ms = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{sec:02},{ms:03}"


def transcribe(source, duration, weights):
    from faster_whisper import WhisperModel

    model = WhisperModel(str(weights), device="cpu", compute_type="int8",
                         cpu_threads=4, num_workers=1, local_files_only=True)
    segments, info = model.transcribe(str(source), beam_size=5, word_timestamps=True,
                                      vad_filter=False, condition_on_previous_text=False)
    transcript = []
    previous = 0.0
    for segment in segments:
        text = " ".join(segment.text.split())
        if not text:
            continue
        if not (math.isfinite(segment.start) and math.isfinite(segment.end)
                and previous <= segment.start < segment.end <= duration + 0.25):
            raise ValueError("Whisper returned an invalid subtitle interval")
        end = min(duration, segment.end)
        if round(end*1000) <= round(segment.start*1000):
            continue
        words = [{"text": word.word, "start": word.start, "end": word.end}
                 for word in segment.words or ()
                 if segment.start-0.05 <= word.start <= word.end <= end+0.05]
        transcript.append({"start": segment.start, "end": end, "text": text, "words": words})
        previous = end
    if not transcript:
        raise ValueError("Whisper produced no reviewable speech")
    subtitles = "\n".join(
        f"{i}\n{stamp(item['start'])} --> {stamp(item['end'])}\n{item['text']}\n"
        for i, item in enumerate(transcript, 1)
    )
    return subtitles, {"language": info.language, "segments": transcript}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--request", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{32}", args.request):
        raise ValueError("invalid specialist request ID")
    root = Path.cwd()
    manifest_path = root / project_path(args.project, args.manifest, {".json"})
    source_path, expected_sha = manifest(json.loads(manifest_path.read_bytes()), args.project)
    source = (root / source_path).resolve(strict=True)
    project = (root / "projects" / args.project).resolve(strict=True)
    if project not in source.parents or source.stat().st_size > MAX_AUDIO_BYTES or sha(source) != expected_sha:
        raise ValueError("source escapes the project or fails size/hash validation")
    metadata = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(source)],
        timeout=15,
    ))
    duration = float(metadata["format"]["duration"])
    if (not 0 < duration <= 120 or not metadata["streams"]
            or any(stream["codec_type"] != "audio" for stream in metadata["streams"])):
        raise ValueError("Whisper pilot requires audio only, up to 120 seconds")
    config = provider("whisper-cpu")
    from huggingface_hub import snapshot_download

    weights = Path(snapshot_download(config["model"], revision=config["revision"], token=False,
                                     allow_patterns=list(config["components"])))
    for name, digest in config["components"].items():
        if sha(weights / name) != digest:
            raise ValueError(f"model component failed verification: {name}")
    subtitles, transcript = transcribe(source, duration, weights)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / OUTPUTS[0]).write_text(subtitles, encoding="utf-8")
    (args.out / OUTPUTS[1]).write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    receipt = {
        "schema": RECEIPT_SCHEMA, "status": "technical_pass", "creative_status": "needs_review",
        "request_id": args.request, "project_id": args.project, "provider": config["id"],
        "source_commit": os.environ["GITHUB_SHA"], "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "source_sha256": expected_sha, "duration_seconds": duration,
        "model_revision": config["revision"], "outputs": {name: sha(args.out / name) for name in OUTPUTS},
    }
    (args.out / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
