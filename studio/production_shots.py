#!/usr/bin/env python3
"""Build canonical shot packages from a locked script and real media evidence."""
from __future__ import annotations
import json, shutil, tempfile
from pathlib import Path
import server as base
import production_project
import production_storyboard

def _read_json(path,default):
    try:return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:return default

def _write_json(path,payload):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(payload,indent=2,sort_keys=True)+"\n",encoding="utf-8")

def _project(project_id):
    current=production_project.status(project_id)
    if not current.get("initialized"):raise RuntimeError("production workspace is not initialized")
    return current,Path(current["engine_root"]),Path(current["project_dir"])

def _assets(project_id):
    with base.LOCK:return {str(a.get("id")):dict(a) for a in base.STATE["assets"] if a.get("project")==project_id}

def template(project_id):
    current,_engine,project_dir=_project(project_id)
    script=_read_json(project_dir/"SCRIPT.json",{});entries=script.get("entries") if isinstance(script.get("entries"),list) else []
    manifest=_read_json(project_dir/"ASSET_MANIFEST.json",{"assets":[]}); manifest_map={str(x.get("id")):x for x in manifest.get("assets",[]) if isinstance(x,dict) and x.get("id")}
    assets=[]
    for a in _assets(project_id).values():
        if a.get("status")!="ready" or not a.get("sha256") or a.get("kind") in {"runner_workprint", "research_workprint", "assembly_workprint"}:continue
        m=manifest_map.get(str(a.get("id")),{})
        assets.append({"id":a.get("id"),"filename":a.get("filename"),"content_type":a.get("content_type"),"sha256":a.get("sha256"),"thumbnail_url":a.get("thumbnail_url"),"proxy_url":a.get("proxy_url"),"source_url":a.get("source_url"),"origin":a.get("origin") or m.get("origin") or "ingested","kind":a.get("kind") or m.get("kind"),"role":a.get("role") or m.get("role"),"creative_status":a.get("creative_status") or m.get("creative_status") or "available","generation":a.get("generation") or m.get("generation"),"render_shot_id":a.get("render_shot_id")})
    shots=[]
    package_root=project_dir/"shot_packages"
    for e in entries:
        if not isinstance(e,dict):continue
        shot_id=str(e.get("shot_id") or "")
        pkg=_read_json(package_root/shot_id/"package.json",{}) if shot_id else {}
        assigned=[str(x.get("asset_id")) for x in pkg.get("media_evidence",[]) if isinstance(x,dict) and x.get("asset_id")]
        shots.append({"shot_id":shot_id,"start_frame":e.get("start_frame"),"end_frame":e.get("end_frame"),"story_action":e.get("story_action"),"visual_media":e.get("visual_media"),"animation_behavior":e.get("animation_behavior"),"music_cues":e.get("music_cues",[]),"lyric_cue":e.get("lyric_cue"),"transition":e.get("transition"),"assigned_asset_ids":assigned,"package_ready":bool(pkg.get("media_evidence")),"missing_media":not bool(pkg.get("media_evidence"))})
    return {**current,"shots":shots,"assets":assets,"target_fps":script.get("target_fps"),"available_asset_count":len(assets),"missing_shot_count":sum(1 for s in shots if s["missing_media"])}

def build_packages(project_id,assignments):
    current,engine,project_dir=_project(project_id)
    if current.get("stage")!="STORYBOARD_LOCKED":raise RuntimeError("shot packages require STORYBOARD_LOCKED stage")
    script=_read_json(project_dir/"SCRIPT.json",{})
    if not script.get("locked") or not isinstance(script.get("entries"),list) or not script.get("entries"):raise RuntimeError("locked SCRIPT.json is required")
    entries=script["entries"];shot_ids=[str(x.get("shot_id") or "").strip() for x in entries if isinstance(x,dict)]
    if len(shot_ids)!=len(entries) or any(not x for x in shot_ids):raise RuntimeError("script contains an entry without shot_id")
    if len(set(shot_ids))!=len(shot_ids):raise RuntimeError("script contains duplicate shot_id values")
    by_shot={}
    for raw in assignments:
        if not isinstance(raw,dict) or not str(raw.get("shot_id") or "").strip():continue
        shot_id=str(raw["shot_id"]).strip()
        if shot_id in by_shot:raise ValueError(f"duplicate assignment for {shot_id}")
        by_shot[shot_id]=raw
    unknown=sorted(set(by_shot)-set(shot_ids))
    if unknown:raise ValueError("assignments reference unknown script shots: "+", ".join(unknown))
    asset_map=_assets(project_id);prepared=[];used_assets=set()
    for entry in script["entries"]:
        shot_id=str(entry.get("shot_id") or "").strip()
        assignment=by_shot.get(shot_id,{});asset_ids=assignment.get("asset_ids") if isinstance(assignment.get("asset_ids"),list) else []
        if not asset_ids:raise ValueError(f"{shot_id} requires at least one real media asset")
        evidence=[]
        for asset_id in asset_ids:
            asset=asset_map.get(str(asset_id))
            if not asset:raise ValueError(f"{shot_id} references unknown project asset {asset_id}")
            if asset.get("kind") in {"runner_workprint", "research_workprint", "assembly_workprint"}:raise ValueError("a workprint cannot be assigned as shot source media")
            if asset.get("status")!="ready" or not str(asset.get("sha256") or "").strip():raise RuntimeError(f"{shot_id} asset {asset.get('filename') or asset_id} is not ready/hashed")
            if asset.get("creative_status")=="rejected":raise RuntimeError(f"{shot_id} cannot use rejected asset {asset.get('filename') or asset_id}")
            origin=str(asset.get("origin") or "ingested"); evidence_status="generated" if origin=="generated" else str(assignment.get("status") or "ingested")
            used_assets.add(str(asset_id));evidence.append({"asset_id":str(asset_id),"uri":f"godrender://asset/{asset_id}","name":asset.get("filename"),"sha256":asset.get("sha256"),"status":evidence_status,"role":str(assignment.get("role") or asset.get("role") or "scripted_visual_media"),"content_type":asset.get("content_type"),"origin":origin,"creative_status":asset.get("creative_status") or "available"})
            if asset.get("kind") == "specialist_derivative":
                evidence[-1]["specialist_provenance"] = {"provider":asset["specialist_provider"],
                    "request_id":asset["specialist_request_id"],"input_sha256":asset["specialist_source_sha256"],
                    "receipt_sha256":asset["specialist_receipt_sha256"]}
                if asset.get("usage"):
                    evidence[-1]["usage"]=asset["usage"]
            if asset.get("origin") == "generated":
                if asset.get("creative_status") != "accepted":
                    raise ValueError(f"{shot_id} requires acceptance of its generated media before packaging")
                evidence[-1]["generation"] = asset.get("generation") or {}
        prepared.append((shot_id,{"schema":"godrender.shot-package.v1","shot_id":shot_id,"script_entry":entry,"media_evidence":evidence,"build_notes":str(assignment.get("notes") or "").strip(),"built_at":base.now()}))

    package_root=project_dir/"shot_packages";state_path=project_dir/"PROJECT_STATE.json"
    staging=Path(tempfile.mkdtemp(prefix=".shot_packages.staging-",dir=str(project_dir)))
    backup=project_dir/(".shot_packages.backup-"+staging.name.rsplit("-",1)[-1])
    previous_state=state_path.read_bytes() if state_path.is_file() else None
    swapped=False
    try:
        for shot_id,payload in prepared:
            _write_json(staging/shot_id/"package.json",payload)
        if len(list(staging.glob("*/package.json")))!=len(prepared):raise RuntimeError("staged shot package coverage is incomplete")
        if package_root.exists():package_root.replace(backup)
        staging.replace(package_root);swapped=True
        state=_read_json(state_path,{})
        state["shot_package_count"]=len(prepared);state["shot_packages_built"]=True;state["media_evidence_verified"]=True;state["shot_package_asset_count"]=len(used_assets);_write_json(state_path,state)
        narrative=production_storyboard.run_narrative_guard(project_id)
        if not narrative.get("ok"):raise RuntimeError("canonical narrative guard rejected shot packages: "+str(narrative.get("stdout") or narrative.get("stderr") or "unknown error")[-1800:])
        package_paths=[package_root/shot_id/"package.json" for shot_id,_payload in prepared]
        commit=production_project._git_commit_paths(engine,package_paths+[state_path],"Build real-media shot packages")
        production_project._clear_guard_marker(engine)
        if backup.exists():shutil.rmtree(backup)
        return {**status(project_id),"commit":commit,"narrative_guard":"PASS"}
    except Exception:
        if swapped and package_root.exists():shutil.rmtree(package_root)
        if backup.exists():backup.replace(package_root)
        if previous_state is None:state_path.unlink(missing_ok=True)
        else:state_path.write_bytes(previous_state)
        production_project._clear_guard_marker(engine)
        raise
    finally:
        if staging.exists():shutil.rmtree(staging)

def status(project_id):
    current,_engine,project_dir=_project(project_id);root=project_dir/"shot_packages";packages=[]
    if root.is_dir():
        for pkg in sorted(root.iterdir()):
            if not pkg.is_dir():continue
            data=_read_json(pkg/"package.json",{});evidence=data.get("media_evidence",[]) if isinstance(data.get("media_evidence"),list) else []
            packages.append({"shot_id":data.get("shot_id") or pkg.name,"media_evidence_count":len(evidence),"asset_ids":[x.get("asset_id") for x in evidence if isinstance(x,dict)],"contains_rejected_media":any(isinstance(x,dict) and x.get("creative_status")=="rejected" for x in evidence)})
    state=_read_json(project_dir/"PROJECT_STATE.json",{})
    return {**current,"package_count":len(packages),"packages":packages,"shot_packages_built":bool(state.get("shot_packages_built")),"media_evidence_verified":bool(state.get("media_evidence_verified"))}
