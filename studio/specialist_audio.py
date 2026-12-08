"""Authorize reviewed audio stems for an explicit cue on the existing film clock."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import production_project
import specialist_jobs
import server as base
from general.reusable.tools import specialist_contract as contract
from scripts.run_audio_specialist import audio_metadata

PLAN = "SPECIALIST_MIX.json"
SCHEMA = "godrender.specialist-mix.v1"


def _cue(start, gain):
    if type(start) not in {int,float} or not math.isfinite(start) or not 0<=start<=3600:
        raise ValueError("stem cue must be within the film clock")
    if type(gain) not in {int,float} or not math.isfinite(gain) or not -40<=gain<=0:
        raise ValueError("stem gain must be between -40 and 0 dB")
    return round(start*1000), round(gain,3)


def _reviewed(pid, request):
    _, job=specialist_jobs._read_job(pid,request)
    if job["provider"] not in contract.AUDIO_RESULTS:
        raise ValueError("selected request does not produce a mix stem")
    directory=specialist_jobs._directory(pid)/request
    receipt_path, review_path=directory/"receipt.json", directory/"review.json"
    if not receipt_path.is_file() or not review_path.is_file():
        raise ValueError("import and review the stem before placing a cue")
    receipt=json.loads(receipt_path.read_bytes())
    review=json.loads(review_path.read_bytes())
    if review["status"]!="accepted" or review["receipt_sha256"]!=contract.sha(receipt_path):
        raise PermissionError("the exact stem must be explicitly accepted")
    contract.verify_receipt(receipt,job | {"run_id":receipt["run_id"]},directory)
    source=directory/contract.AUDIO_OUTPUT
    if audio_metadata(source)!=receipt["media"]:
        raise ValueError("decoded stem differs from the runner receipt")
    return source, receipt, review["receipt_sha256"]


def _plan(project):
    path=project/PLAN
    if not path.is_file():
        return {"schema":SCHEMA,"stems":[]}
    doc=json.loads(path.read_bytes())
    if doc.get("schema")!=SCHEMA or not isinstance(doc.get("stems"),list) or len(doc["stems"])>8:
        raise ValueError("invalid specialist mix plan")
    return doc


def place(pid, request, start, gain, remove=False):
    current=production_project.status(pid)
    if current.get("stage") not in {"SHOT_PROOFS_ACCEPTED","FX_LOCKED"}:
        raise ValueError("place stems after shot review and before assembly")
    engine, project=Path(current["engine_root"]),Path(current["project_dir"])
    if not isinstance(request,str) or not re.fullmatch(r"[a-f0-9]{32}",request):
        raise ValueError("valid request ID required")
    if not remove:
        ms, db=_cue(start,gain)
        _, receipt, receipt_sha=_reviewed(pid,request)
        contract.require_opt_in(json.loads((project/"OPERATING_ORDER.json").read_bytes()),receipt["provider"])
        script=json.loads((project/"SCRIPT.json").read_bytes())
        if ms/1000+receipt["media"]["duration_seconds"]>script["total_frames"]/script["target_fps"]+1e-6:
            raise ValueError("stem would exceed the locked film duration")
        row={"request_id":request,"start_ms":ms,"gain_db":db,"receipt_sha256":receipt_sha,
             "role":receipt["role"],"source_sha256":receipt["outputs"][contract.AUDIO_OUTPUT]}
        if receipt["provider"] in contract.RESEARCH_AUDIO:
            row["usage"] = "noncommercial_evaluation"
    with base.LOCK:
        plan=_plan(project)
        plan["stems"]=[item for item in plan["stems"] if item["request_id"]!=request]
        if not remove:
            if len(plan["stems"])>=8:
                raise ValueError("a workprint supports at most eight approved stems")
            plan["stems"].append(row)
        specialist_jobs._store(project/PLAN,plan)
        production_project._git_commit_paths(engine,[project/PLAN],"Record authorized specialist audio cues")
        production_project._clear_guard_marker(engine)
    return plan


def inputs(pid, project, duration):
    rows=_plan(project)["stems"]
    if not rows:
        return []
    order=json.loads((project/"OPERATING_ORDER.json").read_bytes())
    inputs=[]
    for row in rows:
        source, receipt, receipt_hash=_reviewed(pid,row["request_id"])
        contract.require_opt_in(order,receipt["provider"])
        start, gain=_cue(row["start_ms"]/1000,row["gain_db"])
        usage = "noncommercial_evaluation" if receipt["provider"] in contract.RESEARCH_AUDIO else None
        if (row["receipt_sha256"]!=receipt_hash or row["source_sha256"]!=receipt["outputs"][contract.AUDIO_OUTPUT]
                or row["role"]!=receipt["role"] or row.get("usage") != usage
                or start/1000+receipt["media"]["duration_seconds"]>duration+1e-6):
            raise ValueError("approved stem changed or its cue exceeds the locked duration")
        inputs.append((source,row | {"start_ms":start,"gain_db":gain,"provider":receipt["provider"],"model_revision":receipt["model_revision"],"run_id":receipt["run_id"]}))
    return inputs
