"""GodRender admission logic adapted from NeuralMesh's measured resource scheduler,
accepted-set reconciliation and Beta reliability estimator. No inference or dispatch here.
Source: SouthPaw302/NeuralMesh@35f0d23a4eb0d45d3e423d1c741532cbcb04c719.
"""
from __future__ import annotations
from collections import defaultdict
from .scene_coverage import digest

MAX_WORKERS=20
ACTIVE={"running","dispatch_unconfirmed","dispatch_pending"}
READY={"ready","staged"}

def posterior(wins,trials):
    if type(wins) is not int or type(trials) is not int or not 0<=wins<=trials:
        raise ValueError("invalid observed reliability")
    return (wins+1)/(trials+2)

def descendants(tasks):
    children=defaultdict(set)
    ids={t["id"] for t in tasks}
    for task in tasks:
        for dep in task["depends_on"]:
            if dep not in ids:raise ValueError("unknown dependency")
            children[dep].add(task["id"])
    def walk(key,stack):
        if key in stack:raise ValueError("dependency cycle")
        return set().union(*(walk(x,stack|{key})|{x} for x in children[key]))
    return {key:len(walk(key,set())) for key in ids}

def allocate(rows,*,workers=20,total_model_bytes=None):
    """One slot per real runner request. Download bytes are not measured RAM.
    Strict byte budgets defer unknown estimates rather than inventing costs."""
    if type(workers) is not int or not 1<=workers<=MAX_WORKERS:
        raise ValueError("worker cap must be 1..20")
    if total_model_bytes is not None and (type(total_model_bytes) is not int or total_model_bytes<=0):
        raise ValueError("positive model download budget required")
    keys=set();evidence={};active=[]
    for row in rows:
        key=(row["shot"],row["id"])
        if key in keys:raise ValueError("duplicate scene task")
        keys.add(key)
        size=row.get("model_bytes")
        if size is not None and (type(size) is not int or size<=0):raise ValueError("invalid model byte estimate")
        if row["state"] in ACTIVE:active.append(row)
        if row.get("request_id") and row["state"] in {"accepted","failed"}:
            identity=(row["provider"],row["request_id"]);state=row["state"]
            if identity in evidence and evidence[identity]!=state:raise ValueError("conflicting terminal worker evidence")
            evidence[identity]=state
    counts=defaultdict(lambda:{"wins":0,"trials":0})
    for (provider,_),state in evidence.items():
        counts[provider]["trials"]+=1
        counts[provider]["wins"]+=int(state=="accepted")
    reliability={k:dict(v,posterior=posterior(v["wins"],v["trials"])) for k,v in sorted(counts.items())}
    known=sum(row["model_bytes"] for row in active if row.get("model_bytes") is not None)
    unknown=sum(row.get("model_bytes") is None for row in active)
    ready=sorted((row for row in rows if row["state"] in READY),key=lambda r:(r.get("purpose")!="required",-r.get("downstream_count",0),r["shot"],r["id"]))
    admitted=[];deferred=[];available=max(0,workers-len(active))
    for row in ready:
        size=row.get("model_bytes");reason=None
        if len(admitted)>=available:reason="project worker budget"
        elif total_model_bytes is not None:
            if unknown or size is None:reason="model download size not verified"
            elif known+size>total_model_bytes:reason="project model-download budget"
        key={"shot":row["shot"],"task_id":row["id"],"provider":row["provider"]}
        if reason:deferred.append(key|{"reason":reason})
        else:
            admitted.append(key)
            if size is None:unknown+=1
            else:known+=size
    return {"schema":"godrender.mesh-admission.v1","max_workers":workers,"active_workers":len(active),"admitted":admitted,"deferred":deferred,"known_model_download_bytes":known,"unknown_model_sizes":unknown,"model_download_budget":total_model_bytes,"reliability":reliability,"scope":"one Studio coordinator, one project","dispatch_authorized":False,"snapshot_sha256":digest(rows)}

def reconcile(plan,rows):
    """Preserve the full original task denominator, including missing/rejected results."""
    expected={t["id"]:t for t in plan["tasks"]};actual={}
    for row in rows:
        if row["id"] in actual or row["id"] not in expected or row.get("provider")!=expected[row["id"]].get("provider"):
            raise ValueError("conflicting or foreign worker result")
        actual[row["id"]]=row
    slots=[]
    for key,task in expected.items():
        row=actual.get(key,{});state=row.get("state","missing")
        accepted=state=="accepted" and row.get("review",{}).get("accepted") is True and bool(row.get("request_id"))
        slots.append({"task_id":key,"provider":task["provider"],"purpose":task["purpose"],"state":state,"accepted":accepted,"request_id":row.get("request_id"),"review":row.get("review") if accepted else None})
    return {"schema":"godrender.mesh-accepted-set.v1","shot":plan["shot"],"plan_sha256":digest(plan),"slots":slots,"accepted":sum(x["accepted"] for x in slots),"planned":len(slots),"required_complete":all(x["accepted"] for x in slots if x["purpose"]=="required"),"creative_approval":False}
