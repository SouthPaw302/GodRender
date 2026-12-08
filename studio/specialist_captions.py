"""Place a reviewed Whisper sidecar on the locked film clock."""
from __future__ import annotations

import json
import math
from pathlib import Path

import production_project
import specialist_jobs
from general.reusable.tools import specialist_contract as contract
from scripts.run_cpu_specialist import stamp

PLAN = "SPECIALIST_CAPTIONS.json"


def track(pid, project, duration, *, plan=None):
    if plan is None:
        plan_path = project/PLAN
        if not plan_path.is_file():
            return None
        plan = json.loads(plan_path.read_bytes())
    request = plan["request_id"]
    _, job = specialist_jobs._read_job(pid, request)
    if job["provider"] != "whisper-cpu":
        raise ValueError("caption cue requires a Whisper request")
    contract.require_opt_in(json.loads((project/"OPERATING_ORDER.json").read_bytes()), "whisper-cpu")
    root = specialist_jobs._directory(pid)/request
    receipt_path = root/"receipt.json"
    receipt = json.loads(receipt_path.read_bytes())
    review = json.loads((root/"review.json").read_bytes())
    if review.get("status") != "accepted" or review.get("receipt_sha256") != contract.sha(receipt_path) or (plan.get("receipt_sha256") and plan["receipt_sha256"] != review["receipt_sha256"]):
        raise PermissionError("the exact caption receipt must be accepted and placed")
    contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, root)
    offset = plan["start_ms"] / 1000
    segments = json.loads((root/"transcript.json").read_bytes())["segments"]
    lines = []
    previous = 0
    for i, row in enumerate(segments, 1):
        start, end = row["start"] + offset, row["end"] + offset
        if not previous <= start < end <= duration + 0.000001 or round(start*1000) >= round(end*1000):
            raise ValueError("caption timing is outside the locked film clock")
        lines.append(f"{i}\n{stamp(start)} --> {stamp(end)}\n{row['text']}\n")
        previous = end
    if not lines:
        raise ValueError("caption track is empty")
    return "\n".join(lines), {"request_id":request,"receipt_sha256":review["receipt_sha256"],"start_ms":plan["start_ms"],"language":json.loads((root/"transcript.json").read_bytes()).get("language"),"provider":"whisper-cpu","model_revision":receipt["model_revision"],"run_id":receipt["run_id"],"source_sha256":receipt["outputs"]["transcript.json"]}


def place(pid, request, start, remove=False):
    current = production_project.status(pid)
    if current.get("stage") not in {"SHOT_PROOFS_ACCEPTED", "FX_LOCKED"}:
        raise ValueError("place captions after shot review and before assembly")
    project = Path(current["project_dir"])
    path = project/PLAN
    if remove:
        if not path.is_file():
            return {"removed":False}
        path.unlink()
        production_project._git_commit_paths(Path(current["engine_root"]),[path],"Remove approved subtitle placement")
        production_project._clear_guard_marker(Path(current["engine_root"]))
        return {"removed":True}
    if type(start) not in {float,int} or not math.isfinite(start) or not 0 <= start <= 3600:
        raise ValueError("caption offset must be a valid nonnegative time")
    _, job = specialist_jobs._read_job(pid,request)
    if job["provider"] != "whisper-cpu":
        raise ValueError("select a verified Whisper request")
    script=json.loads((project/"SCRIPT.json").read_bytes())
    duration=script["total_frames"]/script["target_fps"]
    plan={"request_id":request,"start_ms":round(start*1000)}
    _, evidence=track(pid,project,duration,plan=plan)
    specialist_jobs._store(path,evidence)
    production_project._git_commit_paths(Path(current["engine_root"]),[path],"Place verified subtitles on the film clock")
    production_project._clear_guard_marker(Path(current["engine_root"]))
    return evidence
