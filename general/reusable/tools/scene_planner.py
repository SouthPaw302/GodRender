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
