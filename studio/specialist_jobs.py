"""Studio lifecycle for CPU specialist candidates. Project media stays in its own workspace."""
from __future__ import annotations

import hashlib
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlencode

import github_actions as actions
import native_workspaces
import production_project
import production_generated
import server as base
from general.reusable.tools import specialist_contract as contract
from general.reusable.tools import mesh_worker

WORKFLOW = "godrender-cpu-specialist.yml"
PREFIX = actions.ROOT + "/actions/workflows/" + WORKFLOW


def _prefix(provider_id):
    if provider_id in contract.EXTRA_PROVIDERS:
        return actions.ROOT + "/actions/workflows/godrender-extra-specialists.yml"
    if provider_id in contract.FLUX_PROVIDERS:
        return actions.ROOT + "/actions/workflows/godrender-image-specialist.yml"
    if provider_id == "ace-step":
        return actions.ROOT + "/actions/workflows/godrender-score-specialist.yml"
    if provider_id in contract.AUDIO_PROVIDERS:
        return actions.ROOT + "/actions/workflows/godrender-audio-specialist.yml"
    if provider_id == contract.MOTION_PROVIDER:
        return actions.ROOT + "/actions/workflows/godrender-motion-specialist.yml"
    if provider_id in contract.IMAGE_OUTPUTS:
        return actions.ROOT + "/actions/workflows/godrender-visual-specialist.yml"
    return PREFIX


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


def _generation(pid, fields):
    info = production_generated.status(pid)
    request = next((job for job in info["requests"] if job["id"]==fields["generation_request_id"]), None)
    if (not request or request["shot_id"]!=fields["shot_id"] or request["capability"]!=contract.GENERATION_PROVIDERS[fields["provider"]]
            or request["prompt"]!=fields["prompt"].strip()):
        raise ValueError("manifest must match an existing shot-scoped native generation request")
    return request


def prepare(pid, args):
    if args.get("approve_public_run") is not True:
        raise PermissionError("approve staging the selected input for public GitHub processing")
    provider_id=args.get("provider")
    available={row["id"] for row in contract.catalog() if row["state"] in {"runner_candidate","research_runner"}}
    if not isinstance(provider_id,str) or provider_id not in available:
        raise ValueError("select a supported specialist provider")
    usage={"ltx-cpu":"checkpoint_terms_accepted"}.get(provider_id)
    if provider_id in contract.RESTRICTED_PROVIDERS:
        usage="noncommercial_evaluation"
    if usage and args.get("approve_usage") is not True:
        raise PermissionError("confirm the selected model's usage terms in the project")
    current=production_project.status(pid)
    project=Path(current["project_dir"])
    order_path=project/"OPERATING_ORDER.json"
    order=json.loads(order_path.read_bytes())
    if order.get("schema") != "godrender.operating-order.v1":
        raise ValueError("configure the project's Operating Order before adding specialists")
    options=args.get("settings") if isinstance(args.get("settings"),dict) else {}
    fields=options.copy()
    if provider_id in contract.GENERATION_PROVIDERS:
        requests=production_generated.status(pid)["requests"]
        request=next((row for row in requests if row["id"]==args.get("generation_request_id")),None)
        if not request or request.get("status")!="requested" or request.get("capability")!=contract.GENERATION_PROVIDERS[provider_id]:
            raise ValueError("select an open native request for this generation capability")
        fields.update(generation_request_id=request["id"],shot_id=request["shot_id"],prompt=request["prompt"])
    if provider_id in contract.TEXT_PROVIDERS:
        text=fields.get("prompt") if provider_id == contract.FLUX_PROVIDER else args.get("text")
        if not isinstance(text,str) or not text.strip():
            raise ValueError("enter approved input text")
        source=text.strip().encode("utf-8")
        if len(source)>contract.source_limit(provider_id):
            raise ValueError("specialist text exceeds the staging limit")
        digest=hashlib.sha256(source).hexdigest()
        suffix=".txt"
    else:
        with base.LOCK:
            asset=dict(base.find_asset(args.get("asset_id")) or {})
        if asset.get("project")!=pid or asset.get("status")!="ready" or asset.get("creative_status")=="rejected":
            raise ValueError("select a ready approved asset from this project")
        source=Path(asset["local_path"])
        if not 0 < source.stat().st_size <= contract.source_limit(provider_id):
            raise ValueError("selected input exceeds the specialist staging limit")
        digest=contract.sha(source)
        if digest!=asset.get("sha256"):
            raise ValueError("selected asset bytes no longer match its approved hash")
        suffix=source.suffix.lower()
        if provider_id==contract.FLUX_EDIT_PROVIDER:
            if asset.get("origin")=="generated" and asset.get("creative_status")!="accepted":raise ValueError("review the generated reference before deriving variants")
            from scripts.run_image_specialist import reference_size,source_dimensions
            fields["edit_size"]=fields.get("edit_size") or reference_size(source)
            target=contract.edit_media(fields["edit_size"]);w,h=source_dimensions(source)
            if abs((target["width"]/target["height"])/(w/h)-1)>.04:raise ValueError("reference edit must preserve source aspect ratio")
    prefix=f"projects/{pid}/specialists"
    source_path=f"{prefix}/inputs/{digest}{suffix}"
    spec=fields | {"schema":contract.JOB_SCHEMA,"project_id":pid,"provider":provider_id,
                   "public_input_and_outputs_approved":True,"source":{"path":source_path,"sha256":digest}}
    contract.manifest(spec,pid,provider_id)
    spec_bytes=json.dumps(spec,sort_keys=True).encode()+b"\n"
    manifest_path=f"{prefix}/{provider_id}-{hashlib.sha256(spec_bytes).hexdigest()[:20]}.json"
    flags=order.get("optional_specialists") or []
    order["optional_specialists"]=sorted(set(flags)|{provider_id})
    if usage:
        order.setdefault("specialist_usage",{})[provider_id]=usage
    engine=Path(current["engine_root"])
    _store(order_path,order)
    production_project._git_commit_paths(engine,[order_path],"Authorize selected specialist in the Operating Order")
    production_project._clear_guard_marker(engine)
    branch=native_workspaces.stage_public(pid,{source_path:source,manifest_path:spec_bytes},explicit_approval=True)
    return {"manifest":manifest_path,"provider":provider_id,"branch":branch["branch"],"published":branch["remote_published"]}


def submit(pid, args):
    if not enabled():
        raise PermissionError("Enable the workstation's specialist jobs before dispatching")
    if args.get("approve_public_run") is not True:
        raise PermissionError("Approve public input and output before dispatch")
    token = actions._token()
    if not token:
        raise RuntimeError("GitHub Actions credentials are required")
    provider_id = args.get("provider")
    if (not isinstance(provider_id, str) or provider_id not in
            {*contract.STILL_PROVIDERS, *contract.VIDEO_PROVIDERS, *contract.TEXT_PROVIDERS, "whisper-cpu"}):
        raise ValueError("provider has no enabled specialist worker")
    visual = provider_id in contract.STILL_PROVIDERS
    video_input = provider_id in contract.VIDEO_PROVIDERS
    text_input = provider_id in contract.TEXT_PROVIDERS
    generation_provider = provider_id in contract.GENERATION_PROVIDERS
    current = production_project.status(pid)
    stages = ({"STORYBOARD_LOCKED","SHOT_PACKAGES_BUILT"} if generation_provider
              else {"SHOT_PACKAGES_BUILT","SHOT_PROOFS_ACCEPTED","FX_LOCKED","ASSEMBLED","FINAL_QC_PASSED"})
    if provider_id in {*contract.AUDIO_RESULTS, *contract.DERIVATIVE_OUTPUTS}:
        stages = stages | {"STORYBOARD_LOCKED"}
    if current.get("stage") not in stages:
        raise ValueError("specialist request requires the provider's authorized production stage")
    current_order = Path(current["project_dir"]) / "OPERATING_ORDER.json"
    contract.require_opt_in(json.loads(current_order.read_bytes()), provider_id)
    native = native_workspaces.status(pid)
    head = native.get("head", "")
    if (not native.get("remote_published") or native.get("branch") != "song/" + pid
            or not re.fullmatch(r"[a-f0-9]{40}", head)):
        raise ValueError("publish the native song branch before dispatching")
    path = contract.project_path(pid, args.get("manifest"), {".json"})
    contract.require_opt_in(json.loads(_tracked(native["path"], head, f"projects/{pid}/OPERATING_ORDER.json", 64*1024)), provider_id)
    spec = json.loads(_tracked(native["path"], head, path, 64*1024))
    source, source_sha = contract.manifest(spec, pid, provider_id)
    if generation_provider:
        _generation(pid,spec)
    limit = contract.source_limit(provider_id)
    source_bytes = _tracked(native["path"],head,source,limit)
    if hashlib.sha256(source_bytes).hexdigest()!=source_sha:
        raise ValueError("published source must match the approved hash")
    if provider_id == contract.FLUX_PROVIDER and source_bytes.decode("utf-8").strip() != spec["prompt"].strip():
        raise ValueError("published FLUX prompt must match the native generation request")
    source_usage=None
    if not text_input:
        with base.LOCK:
            asset = dict(base.find_asset(args.get("asset_id")) or {})
        kind = "image" if visual else "video" if video_input else "audio"
        if (asset.get("project") != pid or asset.get("status") != "ready"
                or not str(asset.get("content_type", "")).startswith(kind+"/")
                or asset.get("creative_status") == "rejected" or asset.get("sha256") != source_sha):
            raise ValueError(f"manifest must match a ready {kind} asset in this project")
        source_file = Path(asset["local_path"])
        if source_file.stat().st_size > limit or contract.sha(source_file) != source_sha:
            raise ValueError("project asset and published source must match the approved hash")
        if asset.get("usage")=="noncommercial_evaluation" or (asset.get("generation") or {}).get("provider")==contract.FLUX_PROVIDER:
            source_usage="noncommercial_evaluation"
    request = hashlib.sha256(f"{pid}\n{head}\n{path}\n{source_sha}\n{provider_id}".encode()).hexdigest()[:32]
    record_path = _directory(pid) / (request + ".json")
    job = {"project_id":pid, "provider":provider_id, "request_id":request,
           "source_commit":head, "source_sha256":source_sha, "branch":native["branch"],
           "manifest":path, "status":"dispatch_pending"}
    if source_usage:
        job["source_usage"]=source_usage
    if generation_provider:
        job.update({key:spec[key] for key in contract.GENERATION_FIELDS})
    if provider_id==contract.FLUX_EDIT_PROVIDER:job["edit_size"]=spec["edit_size"]
    if provider_id in contract.AUDIO_RESULTS:
        job.update({key:spec[key] for key in contract.AUDIO_FIELDS[provider_id]})
    if provider_id == "rife":
        job["target_fps"] = spec["target_fps"]
    with base.LOCK:
        if record_path.exists():
            return _read_job(pid, request)[1]
        _store(record_path, job)
    inputs = {"request_id":request, "expected_commit":head, "manifest":path}
    if provider_id in {*contract.IMAGE_OUTPUTS, *contract.EXTRA_PROVIDERS}:
        inputs["provider"] = provider_id
    try:
        actions._request("POST", _prefix(provider_id)+"/dispatches", {"ref":native["branch"], "inputs":inputs}, token)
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
    data = actions._request("GET", _prefix(job["provider"])+"/runs?"+query, token=actions._token())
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
    return (job | {"run_id":run["id"], "status":run["status"], "conclusion":run.get("conclusion"),
                   "run_attempt":run.get("run_attempt")}
            if run else job)


def hardware(pid, request):
    """Read the actual runner's measured capability artifact, never infer idle capacity."""
    _,job=_read_job(pid,request);run=_run(job)
    if not run or not isinstance(run.get("run_attempt"),int):
        return {"status":"not_observed","request_id":request}
    attempt=run["run_attempt"];run_id=run["id"]
    name=f"godrender-worker-capability-a{attempt}"
    artifacts=actions._request("GET",actions.ROOT+f"/actions/runs/{run_id}/artifacts",token=actions._token()).get("artifacts",[])
    hits=[a for a in artifacts if a.get("name")==name and not a.get("expired")]
    if not hits:return {"status":"not_observed","request_id":request,"run_id":run_id,"attempt":attempt}
    if len(hits)!=1:raise ValueError("ambiguous worker advertisement")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);actions.download_artifact(run_id,name,root,{"capability.json":16384},131072)
        path=root/"capability.json";row=json.loads(path.read_text())
        mesh_worker.verify(row,run_id=run_id,attempt=attempt,commit=job["source_commit"],request=request)
        return {"status":"observed","measurement":row,"sha256":mesh_worker.file_sha(path),"artifact_id":hits[0]["id"],
                "capacity":mesh_worker.capacity(row,contract.provider(job["provider"])),"reservation":False}

def recovery_status(pid,request):
    path,job=_read_job(pid,request);run=_run(job)
    if not run:return {"status":"run_unconfirmed","request_id":request}
    supported=False
    try:
        native=native_workspaces.status(pid)
        workflow=".github/workflows/"+_prefix(job["provider"]).rsplit("/",1)[-1]
        source=_tracked(native["path"],job["source_commit"],workflow,128*1024)
        supported=b"worker_capabilities.py seal" in source and b"format('-a{0}', github.run_attempt)" in source
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        supported=False
    decision=mesh_worker.retry_decision(run,has_import=(_directory(pid)/request).exists(),
        pending_attempt=job.get("retry_pending_attempt"),supported=supported)
    return {"status":decision,"request_id":request,"run_id":run["id"],"attempt":run.get("run_attempt"),"conclusion":run.get("conclusion")}

def recover(pid,request):
    """One bounded rerun of failed jobs on the original immutable GitHub run.
    Caller must hold the project coordinator lock and have explicit recovery approval.
    """
    if not enabled() or not actions._token():raise PermissionError("specialist worker credentials required")
    path,job=_read_job(pid,request)
    current=production_project.status(pid)
    contract.require_opt_in(json.loads((Path(current["project_dir"])/"OPERATING_ORDER.json").read_bytes()),job["provider"])
    with base.LOCK:
        observed=recovery_status(pid,request)
        if observed["status"]!="eligible":return observed
        job["retry_pending_attempt"]=observed["attempt"]
        _store(path,job)
    try:
        actions._request("POST",actions.ROOT+f"/actions/runs/{observed['run_id']}/rerun-failed-jobs",token=actions._token())
    except OSError:
        # A failed connection does not prove GitHub rejected the POST.
        return observed|{"status":"retry_unconfirmed"}
    return observed|{"status":"retry_requested","next_attempt":observed["attempt"]+1}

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
        members = contract.result_files(job["provider"]) | {"receipt.json":contract.MAX_RESULT_BYTES}
        with tempfile.TemporaryDirectory(dir=root) as temp:
            directory = Path(temp)
            attempt=job.get("run_attempt") or 1
            actions.download_artifact(job["run_id"],mesh_worker.artifact_name(request,attempt),directory,
                                      members, sum(members.values())+64*1024)
            receipt = json.loads((directory / "receipt.json").read_bytes())
            contract.verify_receipt(receipt, job, directory)
            if attempt>1 or receipt.get("worker_capability_sha256"):
                observed=hardware(pid,request)
                if observed.get("status")!="observed" or observed["sha256"]!=receipt.get("worker_capability_sha256") or receipt.get("run_attempt")!=attempt:
                    raise ValueError("specialist output is not bound to the current measured runner attempt")
            (directory / "artifact.zip").unlink()
            with base.LOCK:
                if not results.is_dir():
                    shutil.move(str(directory), str(results))
    receipt = json.loads((results / "receipt.json").read_bytes())
    contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, results)
    review_path = results / "review.json"
    result = {"receipt":receipt, "review":json.loads(review_path.read_bytes()) if review_path.is_file() else None}
    if job["provider"] in contract.MOTION_PROVIDERS:
        return result
    if job["provider"] in contract.FLUX_PROVIDERS:
        return result | {"image_name":contract.FLUX_OUTPUT,"image_base64":base64.b64encode((results/contract.FLUX_OUTPUT).read_bytes()).decode("ascii")}
    if job["provider"] in contract.AUDIO_RESULTS:
        return result | {"audio_base64":base64.b64encode((results/contract.AUDIO_OUTPUT).read_bytes()).decode("ascii")}
    if job["provider"] in contract.DERIVATIVE_OUTPUTS:
        name = contract.DERIVATIVE_OUTPUTS[job["provider"]]
        key = "video" if job["provider"] == "rife" else "image"
        return result | {key+"_name":name,key+"_base64":base64.b64encode((results/name).read_bytes()).decode("ascii")}
    if job["provider"] in contract.IMAGE_OUTPUTS:
        name = contract.IMAGE_OUTPUTS[job["provider"]]
        return result | {"image_name": name, "image_base64":base64.b64encode((results/name).read_bytes()).decode("ascii")}
    return result | {"subtitles":(results/"subtitles.srt").read_text(encoding="utf-8"),
                     "transcript":json.loads((results/"transcript.json").read_bytes())}


def review(pid, request, decision, instruction):
    if decision not in {"accepted", "rejected"} or not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("an explicit specialist review decision and instruction are required")
    _, job = _read_job(pid, request)
    if job["provider"] in contract.GENERATION_PROVIDERS:
        raise ValueError("review generated assets through the native generated media candidate controls")
    directory = _directory(pid) / request
    if not directory.is_dir():
        raise ValueError("import the verified candidate before reviewing it")
    receipt = json.loads((directory / "receipt.json").read_bytes())
    contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, directory)
    record = {"status":decision, "instruction":instruction.strip()[:2000],
              "receipt_sha256":contract.sha(directory / "receipt.json"), "reviewed_at":base.now()}
    with base.LOCK:
        if job["provider"] in contract.DERIVATIVE_OUTPUTS and any(
                item.get("project") == pid and item.get("specialist_request_id") == request
                for item in base.STATE["assets"]):
            raise ValueError("the registered derivative is managed through the native shot controls")
        _store(directory / "review.json", record)
    return record


def approved_visual(pid, request, provider_id, source_sha):
    _, job = _read_job(pid, request)
    if job["provider"] != provider_id or job["source_sha256"] != source_sha:
        raise ValueError("specialist input must match the exact locked still and provider")
    directory = _directory(pid) / request
    receipt_path, review_path = directory/"receipt.json", directory/"review.json"
    if not receipt_path.is_file() or not review_path.is_file():
        raise ValueError("import and review the specialist candidate before using it")
    receipt = json.loads(receipt_path.read_bytes())
    decision = json.loads(review_path.read_bytes())
    if decision.get("status") != "accepted" or decision.get("receipt_sha256") != contract.sha(receipt_path):
        raise PermissionError("the exact specialist input has no current approval")
    contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, directory)
    return directory/contract.IMAGE_OUTPUTS[provider_id], receipt


def register_motion(pid, request_id):
    _, job = _read_job(pid, request_id)
    if job["provider"] not in contract.MOTION_PROVIDERS:
        raise ValueError("select a verified motion candidate")
    return _register_generation(pid, request_id, job["provider"])


def register_still(pid, request_id):
    _,job=_read_job(pid,request_id)
    if job["provider"] not in contract.FLUX_PROVIDERS:raise ValueError("select a verified FLUX image candidate")
    return _register_generation(pid,request_id,job["provider"])


def _register_generation(pid, request_id, provider_id):
    _, job = _read_job(pid,request_id)
    if job["provider"] != provider_id:
        raise ValueError("this specialist request is not the selected generated media candidate")
    motion = provider_id in contract.MOTION_PROVIDERS
    output_name = contract.MOTION_OUTPUT if motion else contract.FLUX_OUTPUT
    capability = contract.GENERATION_PROVIDERS[provider_id]
    current = production_project.status(pid)
    if current.get("stage") not in {"STORYBOARD_LOCKED","SHOT_PACKAGES_BUILT"}:
        raise ValueError("register generated media before completing the shot proof stage")
    contract.require_opt_in(json.loads((Path(current["project_dir"])/"OPERATING_ORDER.json").read_bytes()),
                            provider_id)
    generation = _generation(pid,job)
    result = retrieve(pid,request_id)
    source = _directory(pid)/request_id/output_name
    receipt = result["receipt"]
    if motion:
        from scripts.run_motion_specialist import motion_metadata
        media = motion_metadata(source)
    else:
        from scripts.run_image_specialist import image_metadata
        media = image_metadata(source,contract.edit_media(job["edit_size"])) if provider_id==contract.FLUX_EDIT_PROVIDER else image_metadata(source)
    if media!=receipt.get("media"):
        raise ValueError("local media decode differs from the GitHub receipt")
    digest=receipt["outputs"][output_name]
    receipt_hash=contract.sha(source.parent/"receipt.json")
    with base.LOCK:
        asset=next((item for item in base.STATE["assets"] if item.get("project")==pid
                    and item.get("specialist_request_id")==request_id),None)
        if generation.get("status")=="fulfilled" and (not asset or generation.get("asset_id")!=asset["id"]):
            raise RuntimeError("the native generation request already has another candidate")
        if asset:
            if contract.sha(Path(asset["local_path"]))!=digest:
                raise ValueError("existing generated candidate differs from the verified output")
            if generation.get("asset_id")==asset["id"]:
                return {"asset":base.public_asset(asset),"receipt":receipt}
        else:
            asset_id=uuid.uuid4().hex[:12]
            folder=base.ASSET_ROOT/asset_id
            folder.mkdir(parents=True,exist_ok=False)
            output=folder/output_name
            shutil.copyfile(source,output)
            metadata,_=base.ffprobe_metadata(output)
            asset={"id":asset_id,"project":pid,"status":"ready","filename":output.name,
                   "content_type":"video/mp4" if motion else "image/png","local_path":str(output),"folder":str(folder),
                   "source_url":f"/media/{asset_id}/{output.name}","size_bytes":output.stat().st_size,
                   "created_at":base.now(),"updated_at":base.now(),"metadata":metadata,
                   "sha256":digest,"kind":"runner_workprint","creative_status":"needs_review",
                   "specialist_request_id":request_id,"specialist_receipt_sha256":receipt_hash}
            if provider_id in contract.FLUX_PROVIDERS or job.get("source_usage")=="noncommercial_evaluation":
                asset["usage"]="noncommercial_evaluation"
            base.STATE["assets"].append(asset)
            base.STATE["assets"]=base.STATE["assets"][-base.MAX_ASSETS:]
            base.save_state()
        production_generated.register_generated(
            pid,asset_id=asset["id"],shot_id=job["shot_id"],capability=capability,
            request_id=job["generation_request_id"],provider=provider_id,
            model=receipt["model_revision"],prompt=job["prompt"],
            specialist={"request_id":request_id,"receipt_sha256":receipt_hash,"run_id":receipt["run_id"],
                        "input_sha256":receipt["source_sha256"],"source_commit":receipt["source_commit"]},
        )
        return {"asset":base.public_asset(asset),"receipt":receipt}


def register_derivative(pid, request_id):
    from scripts.run_extra_specialist import upscale_metadata, video_metadata

    _, job = _read_job(pid, request_id)
    provider_id = job["provider"]
    if provider_id not in contract.DERIVATIVE_OUTPUTS:
        raise ValueError("select an accepted RIFE or Real-ESRGAN result")
    current = production_project.status(pid)
    if current.get("stage") != "STORYBOARD_LOCKED":
        raise ValueError("register a source derivative before building the shot packages")
    contract.require_opt_in(json.loads((Path(current["project_dir"])/"OPERATING_ORDER.json").read_bytes()), provider_id)
    directory = _directory(pid)/request_id
    receipt_path, review_path = directory/"receipt.json", directory/"review.json"
    if not receipt_path.is_file() or not review_path.is_file():
        raise ValueError("import and review the derivative first")
    name = contract.DERIVATIVE_OUTPUTS[provider_id]
    source = directory/name
    content_type = "video/mp4" if provider_id == "rife" else "image/png"
    with base.LOCK:
        receipt = json.loads(receipt_path.read_bytes())
        decision = json.loads(review_path.read_bytes())
        receipt_hash = contract.sha(receipt_path)
        if decision.get("status") != "accepted" or decision.get("receipt_sha256") != receipt_hash:
            raise ValueError("the exact derivative must be accepted before registration")
        contract.verify_receipt(receipt, job | {"run_id":receipt["run_id"]}, directory)
        measured = video_metadata(source) if provider_id == "rife" else upscale_metadata(source)
        if measured != receipt["media"]:
            raise ValueError("local derivative decode differs from the runner receipt")
        digest = receipt["outputs"][name]
        for item in base.STATE["assets"]:
            if item.get("project") == pid and item.get("specialist_request_id") == request_id:
                if item.get("sha256") != digest or contract.sha(Path(item["local_path"])) != digest:
                    raise ValueError("registered derivative no longer matches the accepted candidate")
                return {"asset":base.public_asset(item), "receipt":receipt}
        asset_id = uuid.uuid4().hex[:12]
        folder = base.ASSET_ROOT/asset_id
        folder.mkdir(parents=True, exist_ok=False)
        output = folder/name
        shutil.copyfile(source, output)
        metadata, _ = base.ffprobe_metadata(output)
        asset = {"id":asset_id, "project":pid, "status":"ready", "filename":name, "content_type":content_type,
                 "local_path":str(output), "folder":str(folder), "source_url":f"/media/{asset_id}/{name}",
                 "size_bytes":output.stat().st_size, "created_at":base.now(), "updated_at":base.now(),
                 "metadata":metadata, "sha256":digest, "creative_status":"accepted", "kind":"specialist_derivative",
                 "specialist_request_id":request_id, "specialist_receipt_sha256":receipt_hash,
                 "specialist_source_sha256":job["source_sha256"], "specialist_provider":provider_id}
        if job.get("source_usage")=="noncommercial_evaluation":
            asset["usage"]="noncommercial_evaluation"
        base.STATE["assets"].append(asset)
        base.STATE["assets"] = base.STATE["assets"][-base.MAX_ASSETS:]
        base.save_state()
    return {"asset":base.public_asset(asset), "receipt":receipt}


def approved_source(pid,asset):
    """Bind an accepted generated/derived asset to the already imported specialist receipt."""
    request=asset.get("specialist_request_id")
    if not request:return None
    if asset.get("project")!=pid or asset.get("creative_status")!="accepted":raise PermissionError("specialist source needs current creative acceptance")
    _,job=_read_job(pid,request)
    provider_id=job["provider"]
    if provider_id not in {*contract.GENERATION_PROVIDERS,*contract.DERIVATIVE_OUTPUTS}:raise ValueError("not a reusable specialist asset")
    directory=_directory(pid)/request
    receipt_path=directory/"receipt.json";receipt=json.loads(receipt_path.read_bytes())
    if contract.sha(receipt_path)!=asset.get("specialist_receipt_sha256"):raise ValueError("asset receipt changed")
    job=job|{"run_id":receipt["run_id"]}
    contract.verify_receipt(receipt,job,directory)
    name=next(iter(contract.result_files(provider_id)))
    if receipt["outputs"][name]!=asset["sha256"] or contract.sha(Path(asset["local_path"]))!=asset["sha256"]:raise ValueError("specialist source bytes changed")
    from general.reusable.tools.scene_coverage import digest
    return {"request":job,"receipt":receipt,"receipt_document_sha256":digest(receipt),"receipt_file_sha256":contract.sha(receipt_path),"asset_sha256":asset["sha256"],"creative_status":"accepted","usage":asset.get("usage")}
