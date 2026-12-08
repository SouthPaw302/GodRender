"""Compile authorized shot requirements into JEV's exhaustive execution plan."""
from __future__ import annotations
import json
from .scene_coverage import ROOT,digest,draft,inventory,required,validate
PROFILE=ROOT/"general/reusable/intelligence/SCENE_PLANNER_PROFILE.json"
def profile():return json.loads(PROFILE.read_text())
def choice(shot_id,direction,options,choose):
    if not isinstance(options,dict) or not 2<=len(options)<=4 or any(not isinstance(x,dict) for x in options.values()):raise ValueError("two to four authorized parameter profiles required")
    if set(options)!=set("ABCD"[:len(options)]):raise ValueError("profile IDs must be consecutive letters")
    request={"shot":shot_id,"direction":direction,"options":options}
    selected=choose(request)
    if selected not in options:raise ValueError("model returned an unauthorized profile")
    p=profile()
    return {"schema":"godrender.model-choice.v1","model":p["model"],"revision":p["revision"],"request":request,"request_sha256":digest(request),"choice":selected,"parameters":options[selected],"authority":p["authority"]}
def verify_choice(shot):
    rec=shot.get("model_choice")
    if rec is None:return False
    p=profile();req=rec.get("request",{})
    if (rec.get("schema")!="godrender.model-choice.v1" or rec.get("model")!=p["model"] or rec.get("revision")!=p["revision"] or rec.get("authority")!=p["authority"] or req.get("shot")!=shot["id"] or rec.get("request_sha256")!=digest(req) or req.get("options",{}).get(rec.get("choice"))!=rec.get("parameters") or any(shot.get("godot_parameters",{}).get(k)!=v for k,v in rec.get("parameters",{}).items())):raise ValueError("model choice not bound to actual parameters")
    return True
def compile_plan(shot,*,direction,scope,dispositions=None,spatial=None,root=ROOT):
    if not isinstance(direction,str) or not direction.strip():raise ValueError("Director intent required")
    if scope not in {"locked_source_living_scene","synthetic_proof","approved_source_shot"}:raise ValueError("unsupported scene scope")
    catalog=inventory(root);must=required(shot,spatial)
    if not must<=set(catalog):raise ValueError("required capability missing from inventory")
    rows={};overrides=dispositions or {}
    if set(overrides)-set(catalog):raise ValueError("unknown override")
    for key,item in catalog.items():
        if key in must:continue
        if key in overrides:rows[key]=overrides[key];continue
        group,ident=key.split(":",1)
        if group=="fx":reason=f"{item.get('name',ident)} ({item.get('family','FX')}) is not in the authored effect list; avoid unrequested pixel changes."
        elif group=="specialist":reason=f"{ident}: no authorized unfulfilled {item.get('capability','specialist')} task or reviewed output bound to this shot; preserve locked inputs; film-level audio handled separately."
        elif group in {"model","planner"}:reason=f"{ident}: no model output selected for this shot."
        elif group=="backend":reason=f"{ident}: not the selected renderer {shot['mode']}; no silent substitution."
        elif group=="media":reason=f"{ident}: not a selected input/treatment for {scope}; requires {item.get('requires','explicit authorization')}."
        elif group=="workflow":reason=f"{ident} ({item.get('category','workflow')}): not an independently executed shot operation in this recipe; project-wide operations have separate scope."
        else:raise ValueError("unclassified inventory group "+group)
        rows[key]={"status":"excluded","reason":reason}
    plan=draft(shot,rows,spatial,root);validate(plan,shot,spatial,root)
    return plan

# Every known specialist must be classified. Registration of a new specialist
# without an orchestration route is an error, not an implicit exclusion.
OPERATION_PROVIDERS={
 "reference_variation":{"flux-edit-cpu"}, "new_image":{"flux-cpu"},
 "motion":{"wan-cpu","ltx-cpu"}, "depth":{"depth-anything"}, "mask":{"sam2"},
 "dialogue":{"qwen-tts","qwen-tts-1.7b","fish-s2"},
 "score":{"ace-step"}, "environment_audio":{"mmaudio","mmaudio-44k"},
 "captions":{"whisper-cpu"}, "upscale":{"real-esrgan"}, "interpolate":{"rife"},
}
OP_SCHEMA="godrender.scene-orchestration.v1"

def operations_plan(*,shot_id,direction,mode,media_capabilities,operations,permitted,choose=None,root=ROOT):
    """Resolve actual worker routes without dispatch or creative approval."""
    import re
    from .workflow_resolver import resolve
    if not isinstance(shot_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",shot_id):raise ValueError("safe scene/shot identity required")
    if not isinstance(direction,str) or not direction.strip():raise ValueError("Director intent required")
    if mode not in {"living_scene","cinematic","hybrid"}:raise ValueError("production mode required")
    catalog=inventory(root)
    registered={k.split(":",1)[1] for k in catalog if k.startswith("specialist:")}
    classified=set().union(*OPERATION_PROVIDERS.values())
    if registered!=classified:raise ValueError("specialist routing inventory drift: "+str(sorted(registered^classified)))
    caps=set(media_capabilities)
    if not caps<={k.split(":",1)[1] for k in catalog if k.startswith("media:")}:raise ValueError("unregistered media capability")
    permitted=set(permitted)
    if not permitted<=registered:raise ValueError("unknown permitted provider")
    if not isinstance(operations,list) or len(operations)>64:raise ValueError("bounded operation list required")
    tasks={}; used=set()
    for raw in operations:
        if not isinstance(raw,dict):raise ValueError("operation must be object")
        key=raw.get("id");kind=raw.get("operation")
        if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",key) or key in tasks:raise ValueError("unique safe operation id required")
        if kind not in OPERATION_PROVIDERS:raise ValueError("unknown operation")
        candidates=sorted(OPERATION_PROVIDERS[kind]&permitted)
        fixed=raw.get("provider")
        if fixed and fixed not in OPERATION_PROVIDERS[kind]:raise ValueError("provider does not implement requested operation")
        if fixed:candidates=[fixed] if fixed in candidates else []
        args=raw.get("args",{})
        if not isinstance(args,dict) or set(args)-{"asset_id","generation_request_id","prompt","text","settings","source_task"}:raise ValueError("unsupported specialist arguments")
        deps=raw.get("depends_on",[])
        if not isinstance(deps,list) or any(not isinstance(x,str) for x in deps) or len(set(deps))!=len(deps):raise ValueError("invalid operation dependencies")
        if args.get("source_task") and args["source_task"] not in deps:raise ValueError("source task must be an explicit dependency")
        selected=None;advice=None
        if len(candidates)==1:selected=candidates[0]
        elif candidates and choose:
            opts={chr(65+i):{"provider":v,"operation":kind,"capability":catalog["specialist:"+v].get("capability"),"usage":catalog["specialist:"+v].get("usage_note","registered profile")} for i,v in enumerate(candidates)}
            advice=choice(shot_id,direction+"; requested operation "+kind,opts,choose)
            selected=advice["parameters"]["provider"]
        task={"id":key,"operation":kind,"provider":selected,"eligible_providers":candidates,"depends_on":deps,"args":args,"model_choice":advice}
        if selected:task.update(status="selected",reason="Explicit authorized provider" if fixed else "Only eligible provider" if len(candidates)==1 else "Pinned Qwen ranked authorized providers");used.add(selected)
        else:task.update(status="blocked" if not candidates else "pending",reason="No eligible authorized provider" if not candidates else "Model or explicit provider choice required")
        tasks[key]=task
    ordered=[];remaining=set(tasks)
    while remaining:
        if any(set(tasks[k]["depends_on"])-set(tasks) for k in remaining):raise ValueError("unknown operation dependency")
        ready=sorted(k for k in remaining if set(tasks[k]["depends_on"])<=set(ordered))
        if not ready:raise ValueError("operation dependency cycle")
        ordered.extend(ready);remaining-=set(ready)
    registry={"workflows":[v for k,v in catalog.items() if k.startswith("workflow:")]}
    workflows={v["id"] for v in resolve(registry,mode,sorted(caps))}
    evaluated={}
    for key,row in catalog.items():
        group,ident=key.split(":",1)
        if group=="specialist":
            requested=[t["id"] for t in tasks.values() if ident in OPERATION_PROVIDERS[t["operation"]]]
            if ident in used:status,why="selected","Selected worker for "+", ".join(t["id"] for t in tasks.values() if t["provider"]==ident)
            elif requested:status,why="alternative","Evaluated for "+", ".join(requested)+"; not selected or not authorized"
            else:status,why="not_requested","No Director-requested "+"/".join(k for k,v in OPERATION_PROVIDERS.items() if ident in v)+" operation"
        elif group=="workflow":
            status,why=("required","Matched canonical workflow resolver; requires downstream evidence") if ident in workflows else ("not_applicable","Canonical resolver did not match declared media/mode")
        elif group=="media":
            status,why=("required","Declared media capability") if ident in caps else ("not_requested","Not in declared media capability set")
        elif group=="planner":
            status,why=("selected","Qwen ranked authorized task routes") if any(t["model_choice"] for t in tasks.values()) else ("not_requested","No ambiguous authorized route")
        else:
            status,why="review_required","Evaluate explicitly in the render/film coverage plan; do not infer execution or exclusion"
        evaluated[key]={"status":status,"reason":why}
    return {"schema":OP_SCHEMA,"shot":shot_id,"direction":direction,"mode":mode,"media_capabilities":sorted(caps),"inventory_sha256":digest(catalog),"evaluated":evaluated,"tasks":[tasks[k] for k in ordered],"required_workflows":sorted(workflows),"creative_approval":False,"dispatch_authorized":False}

def verify_operations(plan,root=ROOT):
    if plan.get("schema")!=OP_SCHEMA or plan.get("inventory_sha256")!=digest(inventory(root)) or set(plan.get("evaluated",{}))!=set(inventory(root)):
        raise ValueError("stale or incomplete orchestration inventory")
    ids=set()
    for t in plan.get("tasks",[]):
        if t["id"] in ids or not set(t["depends_on"])<=ids:raise ValueError("operation dependency order invalid")
        if t.get("provider") and (t["provider"] not in OPERATION_PROVIDERS[t["operation"]] or t["provider"] not in t["eligible_providers"]):raise ValueError("invalid specialist route")
        ids.add(t["id"])
    return True
