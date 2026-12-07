"""Studio lifecycle for CPU specialist candidates. Project media stays in its own workspace."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlencode

import github_actions as actions
import native_workspaces
import production_project
import server as base
from general.reusable.tools import specialist_contract as contract

WORKFLOW = "godrender-cpu-specialist.yml"
PREFIX = actions.ROOT + "/actions/workflows/" + WORKFLOW


def enabled():
    return os.environ.get("GODRENDER_SPECIALIST_JOBS") == "1"


def catalog():
    return {"enabled": enabled(), "credentials_ready": bool(actions._token()),
            "providers": contract.catalog()}


def _directory(pid):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", pid):
        raise ValueError("invalid project ID")
    return base.PROJECT_ROOT / pid / "specialist_jobs"


def _store(path, job):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        staging.write(json.dumps(job).encode())
    Path(staging.name).replace(path)


def _read_job(pid, request):
    if not isinstance(request, str) or not re.fullmatch(r"[a-f0-9]{32}", request):
        raise ValueError("valid specialist request ID required")
    path = _directory(pid) / (request + ".json")
    if not path.is_file():
        raise ValueError("request does not belong to the selected project")
    job = json.loads(path.read_bytes())
    if job.get("project_id") != pid or job.get("request_id") != request:
        raise ValueError("specialist request record does not match the project")
    return path, job


def _tracked(root, commit, path, size_limit):
    spec = f"{commit}:{path}"
    cmd = ["git", "-C", str(root), "cat-file"]
    size = int(subprocess.check_output([*cmd, "-s", spec], timeout=10))
    if size <= 0 or size > size_limit:
        raise ValueError("tracked specialist input violates the size limit")
    return subprocess.check_output([*cmd, "blob", spec], timeout=20)


def submit(pid, args):
    if not enabled():
        raise PermissionError("Enable the workstation's specialist jobs before dispatching")
    if args.get("approve_public_run") is not True:
        raise PermissionError("Approve the public audio input and transcript before dispatch")
    token = actions._token()
    if not token:
        raise RuntimeError("GitHub Actions credentials are required")
    if args.get("provider") != "whisper-cpu":
        raise ValueError("provider has no enabled specialist worker")
    current = production_project.status(pid)
    if current.get("stage") not in {"SHOT_PACKAGES_BUILT", "SHOT_PROOFS_ACCEPTED", "FX_LOCKED", "ASSEMBLED", "FINAL_QC_PASSED"}:
        raise ValueError("specialist review requires locked shot packages or assembled media")
    current_order = Path(current["project_dir"]) / "OPERATING_ORDER.json"
    contract.require_opt_in(json.loads(current_order.read_bytes()))
    native = native_workspaces.status(pid)
    head = native.get("head", "")
    if (not native.get("remote_published") or native.get("branch") != "song/" + pid
            or not re.fullmatch(r"[a-f0-9]{40}", head)):
        raise ValueError("publish the native song branch before dispatching")
    path = contract.project_path(pid, args.get("manifest"), {".json"})
    contract.require_opt_in(json.loads(_tracked(native["path"], head, f"projects/{pid}/OPERATING_ORDER.json", 64*1024)))
    source, source_sha = contract.manifest(
        json.loads(_tracked(native["path"], head, path, 64*1024)), pid,
    )
    with base.LOCK:
        asset = dict(base.find_asset(args.get("asset_id")) or {})
    if (asset.get("project") != pid or asset.get("status") != "ready"
            or not str(asset.get("content_type", "")).startswith("audio/")
            or asset.get("creative_status") == "rejected" or asset.get("sha256") != source_sha):
        raise ValueError("manifest must match a ready audio asset in this project")
    source_file = Path(asset["local_path"])
    if (source_file.stat().st_size > contract.MAX_AUDIO_BYTES or contract.sha(source_file) != source_sha
            or hashlib.sha256(_tracked(native["path"], head, source, contract.MAX_AUDIO_BYTES)).hexdigest() != source_sha):
        raise ValueError("audio bytes and published source must match the approved hash")
    request = hashlib.sha256(f"{pid}\n{head}\n{path}\n{source_sha}\nwhisper-cpu".encode()).hexdigest()[:32]
    record_path = _directory(pid) / (request + ".json")
    job = {"project_id":pid, "provider":"whisper-cpu", "request_id":request,
           "source_commit":head, "source_sha256":source_sha, "branch":native["branch"],
           "manifest":path, "status":"dispatch_pending"}
    with base.LOCK:
        if record_path.exists():
            return _read_job(pid, request)[1]
        _store(record_path, job)
    inputs = {"request_id":request, "expected_commit":head, "manifest":path}
    try:
        actions._request("POST", PREFIX+"/dispatches", {"ref":native["branch"], "inputs":inputs}, token)
    except OSError as exc:
        # GitHub can accept the job before a connection breaks. The same request never sends a second POST.
        job["status"] = "dispatch_unconfirmed"
        job["error"] = "GitHub dispatch could not be confirmed. Refresh this request for its run."
        if getattr(exc, "code", 0) in {401, 403, 404, 422}:
            job["error"] += f" GitHub returned HTTP {exc.code}."
    else:
        job["status"] = "dispatch_requested"
    with base.LOCK:
        _store(record_path, job)
    return job


def _run(job):
    query = urlencode({"branch":job["branch"], "head_sha":job["source_commit"],
                       "event":"workflow_dispatch", "per_page":100})
    data = actions._request("GET", PREFIX+"/runs?"+query, token=actions._token())
    matches = [
        run for run in data.get("workflow_runs", [])
        if run.get("display_title") == "GodRender specialist " + job["request_id"]
        and run.get("head_sha") == job["source_commit"] and run.get("head_branch") == job["branch"]
        and run.get("event") == "workflow_dispatch"
        and (run.get("head_repository") or {}).get("full_name") == actions.REPO
        and type(run.get("id")) is int
    ]
    if len(matches) > 1:
        raise RuntimeError("more than one GitHub run claims this request")
    return matches[0] if matches else None


def status(pid, request):
    if not request:
        return {"requests":[json.loads(path.read_bytes()) for path in
                            sorted(_directory(pid).glob("*.json"), key=lambda p:p.stat().st_mtime, reverse=True)[:25]]}
    _, job = _read_job(pid, request)
    run = _run(job)
    return (job | {"run_id":run["id"], "status":run["status"], "conclusion":run.get("conclusion")}
            if run else job)


def cancel(pid, request):
    token = actions._token()
    if not token:
        raise RuntimeError("GitHub Actions credentials are required")
    job = status(pid, request)
    if job["status"] not in {"queued", "requested", "waiting", "pending", "in_progress"}:
        raise ValueError("request has no cancellable runner job")
    actions._request("POST", actions.ROOT+f'/actions/runs/{job["run_id"]}/cancel', token=token)
    return job | {"status":"cancel_requested"}


def retrieve(pid, request):
    _, job = _read_job(pid, request)
    root = _directory(pid)
    results = root / request
    if not results.is_dir():
        job = status(pid, request)
        if job.get("status") != "completed" or job.get("conclusion") != "success":
            raise ValueError("specialist runner has no successful output to import")
        names = (*contract.OUTPUTS, "receipt.json")
        with tempfile.TemporaryDirectory(dir=root) as temp:
            directory = Path(temp)
            actions.download_artifact(job["run_id"], f"godrender-specialist-{request}", directory,
                                      dict.fromkeys(names, contract.MAX_RESULT_BYTES), 4*1024**2)
            receipt = json.loads((directory / "receipt.json").read_bytes())
            contract.verify_receipt(receipt, job, directory)
            (directory / "artifact.zip").unlink()
            with base.LOCK:
                if not results.is_dir():
                    shutil.move(str(directory), str(results))
    receipt = json.loads((results / "receipt.json").read_bytes())
    contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, results)
    review_path = results / "review.json"
    return {"receipt":receipt, "review":json.loads(review_path.read_bytes()) if review_path.is_file() else None,
            "subtitles":(results / "subtitles.srt").read_text(encoding="utf-8"),
            "transcript":json.loads((results / "transcript.json").read_bytes())}


def review(pid, request, decision, instruction):
    if decision not in {"accepted", "rejected"} or not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("an explicit subtitle-review decision and instruction are required")
    _, job = _read_job(pid, request)
    directory = _directory(pid) / request
    if not directory.is_dir():
        raise ValueError("import the verified subtitle candidate before reviewing it")
    receipt = json.loads((directory / "receipt.json").read_bytes())
    contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, directory)
    record = {"status":decision, "instruction":instruction.strip()[:2000],
              "receipt_sha256":contract.sha(directory / "receipt.json"), "reviewed_at":base.now()}
    with base.LOCK:
        _store(directory / "review.json", record)
    return record
