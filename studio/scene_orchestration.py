"""Studio lifecycle for the existing JEV planner and registered specialist jobs.

Planning is read-only; locking, dispatch and review remain separate explicit actions.
No render or specialist dispatch occurs on import or plan creation.
"""
from __future__ import annotations
import json,re,threading
from pathlib import Path
import server as base
import production_project,production_generated,specialist_jobs
from general.reusable.tools import specialist_contract as contract
from general.reusable.tools.scene_coverage import digest,inventory
from general.reusable.tools.scene_planner import operations_plan,verify_operations
from general.reusable.tools import mesh_scheduler

# A single Studio coordinator serializes state updates and admission; hosted workers
# never share this local state or claim it as a distributed database.
_dispatch_lock=threading.RLock()

def context(pid,shot):
    if not isinstance(shot,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",shot):raise ValueError("safe shot id required")
    current=production_project.status(pid)
    if not current.get("initialized"):raise ValueError("initialize the production")
    folder=Path(current["project_dir"])
    script=json.loads((folder/"SCRIPT.json").read_bytes())
    order=json.loads((folder/"OPERATING_ORDER.json").read_bytes())
    media=json.loads((folder/"MEDIA_PLAN.json").read_bytes())
    if not script.get("locked"):raise ValueError("lock the storyboard before scene orchestration")
    entry=next((x for x in script.get("entries",[]) if x.get("shot_id")==shot),None)
    if entry is None:raise ValueError("scene orchestration requires a locked shot")
    return current,folder,script,order,media,entry

def _paths(pid,shot):
    root=base.PROJECT_ROOT/pid/"scene_orchestration"
    return root/(shot+".plan.json"),root/(shot+".state.json")

def plan(pid,args,choose=None):
    shot=args["shot_id"];current,folder,script,order,media,entry=context(pid,shot)
    direction=args.get("direction") or entry.get("story_action")
    permitted=[]
    for row in contract.catalog():
        try:contract.require_opt_in(order,row["id"]);permitted.append(row["id"])
        except PermissionError:pass
    if choose is None and args.get("use_model",True):
        model=None
        def choose(req):
            nonlocal model
            if model is None:
                from scripts.scene_model_choice import QwenChooser
                model=QwenChooser()
            return model(req)
    result=operations_plan(shot_id=shot,direction=direction,mode=order.get("production_mode") or media.get("production_mode"),media_capabilities=media.get("selected_capabilities",[]),operations=args.get("operations",[]),permitted=permitted,choose=choose)
    result.update(project_id=pid,script_sha256=digest(script),entry_sha256=digest(entry),media_plan_sha256=digest(media),authorized_providers=sorted(permitted))
    return result

def validate_live(pid,doc):
    verify_operations(doc)
    _,_,script,order,media,entry=context(pid,doc["shot"])
    if doc.get("project_id")!=pid or doc.get("script_sha256")!=digest(script) or doc.get("entry_sha256")!=digest(entry) or doc.get("media_plan_sha256")!=digest(media):raise ValueError("locked production inputs changed; replan")
    if doc.get("authorized_providers")!=doc.get("permitted_providers"):raise ValueError("orchestration authorization binding changed")
    for task in doc["tasks"]:
        if task.get("provider"):contract.require_opt_in(order,task["provider"])
    return doc

def lock(pid,args):
    doc=args["plan"]
    if not isinstance(args.get("instruction"),str) or not args["instruction"].strip():raise PermissionError("explicit Director instruction required")
    validate_live(pid,doc)
    if any(t["status"]!="selected" for t in doc["tasks"]):raise ValueError("resolve all blocked or pending task routes before locking")
    path,state=_paths(pid,doc["shot"])
    if state.is_file() and json.loads(state.read_bytes()).get("tasks"):raise ValueError("existing execution state requires deliberate replanning/rollback")
    record={"plan":doc,"plan_sha256":digest(doc),"instruction":args["instruction"].strip()}
    specialist_jobs._store(path,record)
    return record

def _load(pid,shot):
    context(pid,shot);path,state_path=_paths(pid,shot)
    record=json.loads(path.read_bytes());doc=validate_live(pid,record["plan"])
    if record["plan_sha256"]!=digest(doc):raise ValueError("orchestration plan changed")
    state=json.loads(state_path.read_bytes()) if state_path.is_file() else {"plan_sha256":record["plan_sha256"],"tasks":{}}
    if state["plan_sha256"]!=record["plan_sha256"]:raise ValueError("execution state belongs to another plan")
    return doc,state,state_path

def _accepted(pid,request):
    # Existing native candidate controls are the approval authority, never the planner.
    _,job=specialist_jobs._read_job(pid,request)
    with base.LOCK:
        assets=[dict(x) for x in base.STATE["assets"] if x.get("project")==pid and x.get("specialist_request_id")==request and x.get("creative_status")=="accepted"]
    if assets:
        asset=assets[0];specialist_jobs.approved_source(pid,asset)
        return {"accepted":True,"asset_id":asset["id"],"sha256":asset["sha256"]}
    folder=specialist_jobs._directory(pid)/request
    if (folder/"review.json").is_file() and (folder/"receipt.json").is_file():
        review=json.loads((folder/"review.json").read_bytes());receipt=json.loads((folder/"receipt.json").read_bytes())
        if review.get("status")=="accepted" and review.get("receipt_sha256")==contract.sha(folder/"receipt.json"):
            contract.verify_receipt(receipt,job|{"run_id":receipt["run_id"]},folder)
            return {"accepted":True,"receipt_sha256":review["receipt_sha256"]}
    return {"accepted":False}

def status(pid,shot):
    doc,state,_=_load(pid,shot);rows=[];accepted=set()
    for task in doc["tasks"]:
        saved=state["tasks"].get(task["id"],{})
        row=task|{"state":"ready" if set(task["depends_on"])<=accepted else "waiting_dependencies"}
        if saved.get("request_id"):
            request=saved["request_id"];run=specialist_jobs.status(pid,request)
            review=_accepted(pid,request)
            row.update(request_id=request,run_id=run.get("run_id"),run_attempt=run.get("run_attempt"),runner_status=run.get("status"),conclusion=run.get("conclusion"),review=review)
            row["state"]="accepted" if review["accepted"] else "needs_review" if run.get("conclusion")=="success" else "failed" if run.get("status")=="completed" else "dispatch_unconfirmed" if run.get("status")=="dispatch_unconfirmed" else "running"
            if row["state"]=="failed" and run.get("retry_pending_attempt") is not None and (run.get("run_attempt") or 0)<=run["retry_pending_attempt"]:
                row["state"]="dispatch_unconfirmed"
            if review["accepted"]:accepted.add(task["id"])
        elif saved.get("dispatch_pending"):row["state"]="dispatch_pending"
        elif saved.get("manifest") and row["state"]=="ready":row["state"]="staged"
        rows.append(row)
    return {"plan":doc,"tasks":rows,"ready":[r["id"] for r in rows if r["state"] in {"ready","staged"}],"accepted_set":mesh_scheduler.reconcile(doc,rows),"creative_approval":False}

def _rows(pid):
    root=base.PROJECT_ROOT/pid/"scene_orchestration"
    rows=[]
    for path in sorted(root.glob("*.plan.json")):
        shot=path.name.removesuffix(".plan.json");snapshot=status(pid,shot)
        counts=mesh_scheduler.descendants(snapshot["plan"]["tasks"])
        for task in snapshot["tasks"]:
            profile=contract.provider(task["provider"])
            rows.append(task|{"shot":shot,"downstream_count":counts[task["id"]],"model_bytes":profile.get("model_bytes")})
    return rows

def hardware(pid):
    from general.reusable.tools.partition_runtime import compatibility
    rows=_rows(pid)
    measurements=[]
    for task in rows:
        if task.get("request_id"):
            measurements.append({"shot":task["shot"],"task_id":task["id"],"provider":task["provider"],**specialist_jobs.hardware(pid,task["request_id"])})
    return {"workers":measurements,"partition_compatibility":compatibility(),"scope":"observed actual run attempts; not idle reservations","dispatch_authorized":False}

def schedule(pid):
    current=production_project.status(pid)
    order=json.loads((Path(current["project_dir"])/"OPERATING_ORDER.json").read_bytes())
    limits=order.get("mesh_limits") or {}
    if not isinstance(limits,dict) or set(limits)-{"workers","total_model_bytes"}:raise ValueError("invalid project mesh limits")
    return mesh_scheduler.allocate(_rows(pid),workers=limits.get("workers",20),total_model_bytes=limits.get("total_model_bytes"))

def recover(pid,args):
    """Explicitly authorized recovery sweep; no timer or new production plan."""
    if args.get("approve_recovery") is not True or args.get("approve_public_run") is not True:
        raise PermissionError("approve bounded failed-worker recovery and public processing")
    with _dispatch_lock:
        current=production_project.status(pid)
        order=json.loads((Path(current["project_dir"])/"OPERATING_ORDER.json").read_bytes())
        limits=order.get("mesh_limits") or {}
        if not isinstance(limits,dict) or set(limits)-{"workers","total_model_bytes"}:raise ValueError("invalid project mesh limits")
        rows=_rows(pid);eligible={};decisions=[]
        for task in rows:
            if task["state"]!="failed" or not task.get("request_id"):continue
            result=specialist_jobs.recovery_status(pid,task["request_id"])
            decisions.append({"shot":task["shot"],"task_id":task["id"],**result})
            if result["status"]=="eligible":
                eligible[(task["shot"],task["id"])]=task
        admission=mesh_scheduler.allocate([row|{"state":"ready"} if (row["shot"],row["id"]) in eligible else row|{"state":"not_recovery"} if row["state"] in mesh_scheduler.READY else row for row in rows],workers=limits.get("workers",20),total_model_bytes=limits.get("total_model_bytes"))
        results=[]
        for item in admission["admitted"]:
            key=item["shot"],item["task_id"];task=eligible[key]
            _load(pid,task["shot"])
            contract.require_opt_in(order,task["provider"])
            results.append(item|specialist_jobs.recover(pid,task["request_id"]))
        return {"decisions":decisions,"retries":results,"deferred":admission["deferred"],"max_attempts":2,"creative_approval":False}

def dispatch(pid,args):
    if args.get("approve_dispatch") is not True or args.get("approve_public_run") is not True:
        raise PermissionError("explicit worker dispatch and public input/output approval required")
    with _dispatch_lock:
        return _dispatch(pid,args)

def _dispatch(pid,args):
    if args.get("approve_dispatch") is not True or args.get("approve_public_run") is not True:raise PermissionError("explicit worker dispatch and public input/output approval required")
    shot=args["shot_id"];doc,state,state_path=_load(pid,shot)
    task=next((t for t in doc["tasks"] if t["id"]==args["task_id"]),None)
    if not task or task["status"]!="selected":raise ValueError("task not selected in locked plan")
    saved=state["tasks"].setdefault(task["id"],{})
    if saved.get("request_id"):return specialist_jobs.status(pid,saved["request_id"])
    if saved.get("dispatch_pending"):raise RuntimeError("prior submission uncertain; reconcile the existing job before another dispatch")
    admission=schedule(pid)
    if not any(x["shot"]==shot and x["task_id"]==task["id"] for x in admission["admitted"]):raise ValueError("task not admitted by project worker/dependency budget")
    reviews={}
    for dependency in task["depends_on"]:
        request=state["tasks"].get(dependency,{}).get("request_id")
        if not request:raise ValueError("dependency has not executed")
        reviews[dependency]=_accepted(pid,request)
        if not reviews[dependency]["accepted"]:raise ValueError("dependency output has not been accepted")
    provider=task["provider"];contract.require_opt_in(context(pid,shot)[3],provider)
    if provider in contract.RESTRICTED_PROVIDERS or provider=="ltx-cpu":
        if args.get("approve_usage") is not True:raise PermissionError("explicit usage terms approval required")
    inputs=dict(task["args"]);source_task=inputs.pop("source_task",None)
    if source_task:
        if not reviews[source_task].get("asset_id"):raise ValueError("source dependency requires a registered accepted media asset")
        inputs["asset_id"]=reviews[source_task]["asset_id"]
    if provider in contract.GENERATION_PROVIDERS and not inputs.get("generation_request_id"):
        if not saved.get("generation_request_id"):
            request=production_generated.request_generation(pid,shot_id=shot,capability=contract.GENERATION_PROVIDERS[provider],prompt=inputs.get("prompt",""),provider_hint=provider,notes=doc["direction"])
            saved["generation_request_id"]=request["request"]["id"];specialist_jobs._store(state_path,state)
        inputs["generation_request_id"]=saved["generation_request_id"]
    inputs.pop("prompt",None)
    if not saved.get("manifest"):
        prepared=specialist_jobs.prepare(pid,inputs|{"provider":provider,"approve_public_run":True,"approve_usage":args.get("approve_usage") is True})
        saved["manifest"]=prepared["manifest"];specialist_jobs._store(state_path,state)
    # Persist ownership before the network call. A crash or uncertain POST does not
    # authorize another dispatch. Existing specialist_jobs handles exact-request idempotency.
    saved["dispatch_pending"]=True;specialist_jobs._store(state_path,state)
    job=specialist_jobs.submit(pid,{"provider":provider,"manifest":saved["manifest"],"asset_id":inputs.get("asset_id"),"approve_public_run":True})
    saved["request_id"]=job["request_id"];saved.pop("dispatch_pending",None);specialist_jobs._store(state_path,state)
    return job

def verify_film(pid,film):
    """Reconcile locked required worker outputs against actual exported film evidence."""
    root=base.PROJECT_ROOT/pid/"scene_orchestration"
    used={(x["provider"],x["request_id"]) for x in film.get("specialist_consumption",[])}
    result=[]
    for path in sorted(root.glob("*.plan.json")):
        shot=path.name.removesuffix(".plan.json");doc,state,_=_load(pid,shot)
        for task in doc["tasks"]:
            request=state["tasks"].get(task["id"],{}).get("request_id")
            matched=bool(request and (task["provider"],request) in used)
            if task["purpose"]=="required":
                if not matched or not _accepted(pid,request)["accepted"]:raise ValueError("required specialist output absent from final film: "+shot+"/"+task["id"])
                status="consumed"
            elif matched:status="consumed"
            elif request:
                review=_accepted(pid,request)
                if review["accepted"]:status="reviewed_library_candidate_not_used"
                else:
                    with base.LOCK:
                        rejected=any(x.get("project")==pid and x.get("specialist_request_id")==request and x.get("creative_status")=="rejected" for x in base.STATE["assets"])
                    if not rejected:raise ValueError("candidate still awaits review: "+shot+"/"+task["id"])
                    status="rejected_candidate_not_used"
            else:raise ValueError("selected candidate was never executed: "+shot+"/"+task["id"])
            result.append({"shot":shot,"task_id":task["id"],"provider":task["provider"],"request_id":request,"purpose":task["purpose"],"status":status})
    return result
