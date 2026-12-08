"""Canonical per-shot inventory and fail-closed accounting; no creative authority."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from .jev_decision import decide

ROOT=Path(__file__).resolve().parents[3]
SCHEMA="godrender.scene-coverage.v1"
BACKENDS={"still_fx":"backend:still-fx","video_fx":"backend:video-fx","godot":"backend:godot"}
def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def inventory(root=ROOT):
    root=Path(root)/"general/reusable"
    def read(name): return json.loads((root/name).read_text())
    rows={}
    def add(key,item):
        if key in rows: raise ValueError("duplicate inventory identity "+key)
        rows[key]=item
    for item in read("MEDIA_CAPABILITY_MATRIX.json")["capabilities"]: add("media:"+item["id"],item)
    for item in read("STANDARD_WORKFLOW_REGISTRY.json")["workflows"]: add("workflow:"+item["id"],item)
    for item in read("intelligence/SPECIALIST_REGISTRY.json")["providers"]: add("specialist:"+item["id"],item)
    models=read("intelligence/MODEL_REGISTRY.json")["models"]
    for key,item in (models.items() if isinstance(models,dict) else ((x["id"],x) for x in models)): add("model:"+key,item)
    for key,item in read("fx_v2/registry.json")["effects"].items(): add("fx:"+key,item)
    planner=read("intelligence/SCENE_PLANNER_PROFILE.json")
    add("planner:"+planner["id"],planner)
    for key in BACKENDS.values(): add(key,{"id":key,"kind":"native_render"})
    return rows
def required(shot,spatial=None):
    mode=shot["mode"]
    result={BACKENDS[mode],"workflow:WF-RENDER-DELIVERY"}
    if mode=="godot": result.update({"media:godot_scene","workflow:WF-GODOT-SCENE"})
    bound=shot.get("godot_inputs",{})
    if bound:
        if mode!="godot" or "source" not in bound:raise ValueError("Godot input set requires native mode and source")
        result.update({"media:source_images","media:authorized_source_images"})
        if "depth" in bound:result.update({"specialist:depth-anything","media:depth_25d"})
        if "subject" in bound:result.add("specialist:sam2")
    if shot.get("reference_variant"):
        if "variant" not in bound:raise ValueError("reference variant texture missing")
        result.update({"specialist:flux-edit-cpu","media:generated_stills"})
    if shot.get("source_specialist"):
        provider=shot["source_specialist"]["request"]["provider"]
        from .specialist_contract import GENERATION_PROVIDERS,DERIVATIVE_OUTPUTS
        if provider not in {*GENERATION_PROVIDERS,*DERIVATIVE_OUTPUTS}:raise ValueError("unsupported reusable specialist source")
        result.add("specialist:"+provider)
        if provider in GENERATION_PROVIDERS:result.add("media:"+GENERATION_PROVIDERS[provider])
    if shot.get("model_choice") is not None:
        from .scene_planner import verify_choice
        if verify_choice(shot):result.add("planner:qwen-scene-planner")
    result.update("fx:"+x for x in shot.get("fx_ids",[]))
    result.update("specialist:"+x for x in (spatial or shot.get("spatial",{})))
    if "depth-anything" in (spatial or shot.get("spatial",{})): result.add("media:depth_25d")
    return result
def draft(shot,dispositions=None,spatial=None,root=ROOT):
    """JEV proposes required execution; other items stay pending until evaluated."""
    catalog=inventory(root); must=required(shot,spatial)
    supplied=dispositions or {}
    if set(supplied)-set(catalog): raise ValueError("unknown capability in dispositions")
    entries={}
    for key in catalog:
        if key in must:
            entries[key]={"status":"selected","reason":"Required by declared shot execution"}
            if key in supplied and supplied[key].get("status")!="selected":
                raise ValueError("required capability cannot be excluded: "+key)
        else:
            entries[key]=supplied.get(key,{"status":"pending","reason":""})
    return {"schema":SCHEMA,"shot":shot["id"],"shot_sha256":digest(shot),"inventory_sha256":digest(catalog),"entries":entries}
def validate(plan,shot,spatial=None,root=ROOT):
    catalog=inventory(root);must=required(shot,spatial)
    if not isinstance(plan,dict) or plan.get("schema")!=SCHEMA or plan.get("shot")!=shot["id"] or plan.get("shot_sha256")!=digest(shot):
        raise ValueError("missing or stale per-shot capability plan")
    if plan.get("inventory_sha256")!=digest(catalog): raise ValueError("capability inventory changed; re-evaluate shot")
    entries=plan.get("entries")
    if not isinstance(entries,dict) or set(entries)!=set(catalog):
        raise ValueError("capability inventory coverage mismatch")
    for key,row in entries.items():
        if not isinstance(row,dict) or row.get("status") not in {"selected","excluded"} or not isinstance(row.get("reason"),str) or not row["reason"].strip():
            raise ValueError("unevaluated or blocked capability: "+key)
        if key in must and row["status"]!="selected": raise ValueError("required capability omitted: "+key)
        if key.startswith("fx:") and row["status"]=="selected" and catalog[key].get("gate_status")!="approved":
            raise ValueError("selected FX is not approved: "+key)
    selected={key for key,row in entries.items() if row["status"]=="selected"}
    if (selected & set(BACKENDS.values()))!={BACKENDS[shot["mode"]]}: raise ValueError("renderer selection disagrees with shot")
    decision=decide({"gate":"PASS","checks":{"complete_inventory":True,"required_capabilities":True},"next_action_permitted":True})
    if decision["decision"]!="CONTINUE": raise ValueError("JEV did not permit execution")
    return selected
def receipt(plan,shot,render_receipt,spatial=None,root=ROOT):
    """Reconcile the actual native output; selection alone cannot prove consumption."""
    selected=validate(plan,shot,spatial,root)
    if render_receipt.get("shot")!=shot["id"] or render_receipt.get("mode")!=shot["mode"] or not render_receipt.get("video_sha256") or not render_receipt.get("frames"):
        raise ValueError("render receipt does not match planned shot")
    proven={BACKENDS[shot["mode"]],"workflow:WF-RENDER-DELIVERY"}
    if shot["mode"]=="godot":
        if not render_receipt.get("godot_graphical_output"): raise ValueError("Godot graphical proof missing")
        proven.update({"media:godot_scene","workflow:WF-GODOT-SCENE"})
        if shot.get("godot_inputs"):
            bound=render_receipt.get("godot_input_consumption",{})
            expected={k:v["sha256"] for k,v in shot["godot_inputs"].items() if k!="analysis"}
            if bound.get("loaded_textures")!=expected or bound.get("parameters")!=shot.get("godot_parameters",{}):raise ValueError("bound scene texture/parameter consumption missing")
            if render_receipt.get("source_sha256")!=expected["source"]:raise ValueError("native source binding mismatch")
            proven.update({"media:source_images","media:authorized_source_images"})
            if shot.get("reference_variant"):
                if bound.get("reference_variant")!=shot["reference_variant"] or not 0<bound["parameters"].get("variant_weight",0)<=.5:raise ValueError("FLUX reference derivative not consumed")
                proven.update({"specialist:flux-edit-cpu","media:generated_stills"})
    if shot.get("model_choice") is not None:
        from .scene_planner import verify_choice
        if not verify_choice(shot) or render_receipt.get("model_choice")!=shot["model_choice"] or not render_receipt.get("godot_input_consumption"):raise ValueError("model plan was not consumed")
        proven.add("planner:qwen-scene-planner")
    if shot.get("source_specialist"):
        from render.specialist_consumption import expected_source
        from .specialist_contract import GENERATION_PROVIDERS
        expected=expected_source(shot)
        if render_receipt.get("source_specialist_consumption")!=expected or render_receipt.get("source_sha256")!=expected["output_sha256"]:raise ValueError("reviewed specialist output was not consumed")
        provider=expected["provider"];proven.add("specialist:"+provider)
        if provider in GENERATION_PROVIDERS:proven.add("media:"+GENERATION_PROVIDERS[provider])
    proven.update("fx:"+x for x in render_receipt.get("fx_executed",[]))
    used={x.get("provider") for x in render_receipt.get("spatial_inputs",[])}
    proven.update("specialist:"+x for x in used if x)
    if "depth-anything" in used: proven.add("media:depth_25d")
    missing=selected-proven
    if missing: raise ValueError("selected capabilities lack actual execution/consumption: "+", ".join(sorted(missing)))
    if proven-selected: raise ValueError("unplanned execution: "+", ".join(sorted(proven-selected)))
    return {"schema":"godrender.scene-coverage-receipt.v1","shot":shot["id"],"plan_sha256":digest(plan),"inventory_sha256":plan["inventory_sha256"],"video_sha256":render_receipt["video_sha256"],"executed_and_consumed":sorted(proven),"creative_approval":False}
