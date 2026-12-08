"""Bind locked Studio project assets and approved spatial outputs to native Godot."""
from __future__ import annotations
import json,shutil
from pathlib import Path
import server as base
import specialist_jobs
from render.illustration_stage import SCENE,parameters
from general.reusable.tools.specialist_contract import sha,IMAGE_OUTPUTS

def _asset(pid,asset_id,package):
    with base.LOCK:
        asset=dict(base.find_asset(asset_id) or {})
    if asset.get("project")!=pid or asset.get("status")!="ready" or asset.get("creative_status")=="rejected" or not str(asset.get("content_type","")).startswith("image/"):
        raise ValueError("Godot texture must be a ready, authorized project image")
    if (asset.get("origin")=="generated" or asset.get("specialist_request_id")) and asset.get("creative_status")!="accepted":
        raise PermissionError("review generated/derived texture first")
    if not any(row.get("asset_id")==asset_id and row.get("sha256")==asset.get("sha256") for row in package.get("media_evidence",[])):
        raise ValueError("Godot texture must belong to the locked shot package")
    path=Path(asset["local_path"]).resolve()
    if base.ASSET_ROOT.resolve() not in path.parents or sha(path)!=asset["sha256"]:raise ValueError("Godot texture source changed")
    return asset,path

def bind(pid,job,record,package,output,*,fps):
    root=output/"godot-inputs";root.mkdir(parents=True,exist_ok=False)
    asset,path=_asset(pid,job["asset_id"],package)
    records={}
    def add(role,src):
        dst=root/(role+src.suffix.lower());shutil.copyfile(src,dst)
        records[role]={"path":dst.name,"sha256":sha(dst)}
    add("source",path)
    lineage=specialist_jobs.approved_source(pid,asset)
    if lineage:record["source_specialist"]=lineage
    analysis={"source_sha256":asset["sha256"],"models":{}}
    for field,provider,role in (("depth_request","depth-anything","depth"),("mask_request","sam2","subject")):
        if job.get(field):
            sidecar,receipt=specialist_jobs.approved_visual(pid,job[field],provider,asset["sha256"])
            add(role,sidecar)
            analysis["models"][provider]={"sha256":records[role]["sha256"],"model_revision":receipt["model_revision"],"receipt":receipt}
    if analysis["models"]:
        out=root/"analysis.json";out.write_text(json.dumps(analysis,sort_keys=True));records["analysis"]={"path":out.name,"sha256":sha(out)}
    masks=job.get("godot_mask_assets") or {}
    if not isinstance(masks,dict) or set(masks)-{"window","lamp","foreground"}:raise ValueError("unknown authored texture mask")
    for role,aid in masks.items():_,path=_asset(pid,aid,package);add(role,path)
    record["godot_inputs"]=records
    raw=dict(job.get("godot_parameters") or {})
    options=job.get("model_options")
    if options:
        from general.reusable.tools.scene_planner import choice
        from scripts.scene_model_choice import QwenChooser
        for candidate in options.values():parameters(raw|candidate,fps=fps,duration=record["seconds"],start=record["start_frame"]/fps,roles=records)
        direction=package["script_entry"].get("animation_behavior") or package["script_entry"].get("story_action")
        if not isinstance(direction,str) or not direction.strip():raise ValueError("locked Director direction required for model choice")
        selected=choice(record["id"],direction,options,QwenChooser())
        raw.update(selected["parameters"]);record["model_choice"]=selected
    if record["scene"]==SCENE:
        record["godot_parameters"]=parameters(raw,fps=fps,duration=record["seconds"],start=record["start_frame"]/fps,roles=records)
    else:
        if options:raise ValueError("model profile selection requires the bounded reusable scene")
        record["godot_parameters"]=raw|{"fps":fps,"duration":record["seconds"],"start":record["start_frame"]/fps}
    return root,asset.get("usage")
