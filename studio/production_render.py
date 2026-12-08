"""Studio local reviewed-shot renderer, using exactly the same FXExecutor as CI."""
from __future__ import annotations
import json
import shutil
import sys
import tempfile
import uuid
import subprocess
from pathlib import Path
import server as base
import production_project
import github_actions
import native_workspaces
import specialist_jobs
import brain_evidence

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"render"))
from godrender_runtime import manifest_load,render_one,sha256,SCHEMA


def prepare_cloud(pid, *, approved):
    """Stage the same accepted pictures, original song and cues used by local assembly."""
    import hashlib
    import production_assembly as local
    import production_fx
    import specialist_audio
    import specialist_captions

    if approved is not True:
        raise PermissionError("explicitly approve staging this accepted cut for public GitHub rendering")
    current=production_project.status(pid)
    if current.get("stage") != "FX_LOCKED" or not production_fx.verify(pid).get("ok"):
        raise ValueError("verify the FX lock before preparing the GitHub cut")
    folder=Path(current["project_dir"])
    script=local._read(folder/"SCRIPT.json",{})
    entries=script["entries"]; fps=script["target_fps"]
    if not script.get("locked") or not entries or int(fps)!=fps:
        raise ValueError("GitHub preparation needs a locked whole-frame timeline")
    requirements=local._read(folder/"FX_REQUIREMENTS.json",{})
    pictures=local.approved_pictures(pid,folder,entries,requirements)
    music=local._read(folder/"MUSIC_ANALYSIS.json",{})
    bed=local._asset(music.get("source_asset_id")) or {}
    if bed.get("project")!=pid or not bed.get("local_path"):
        raise ValueError("the locked source song is unavailable")
    song=Path(bed["local_path"])
    if sha256(song)!=bed.get("sha256"):
        raise ValueError("source song changed after ingestion")
    duration=script["total_frames"]/fps
    stems=specialist_audio.inputs(pid,folder,duration)
    captions=specialist_captions.track(pid,folder,duration)
    prefix=f"projects/{pid}/approved-cut"
    files={}

    def media(source, digest, suffix):
        name=f"{prefix}/media/{digest}{suffix}"
        files[name]=source
        return {"path":name,"sha256":digest}

    shots=[]
    for entry,(source,asset,proof,receipt,_) in zip(entries,pictures):
        frames=entry["end_frame"]-entry["start_frame"]+1
        shots.append({"id":entry["shot_id"],"start_frame":entry["start_frame"],"seconds":frames/fps,
                      "mode":"video_fx","video":media(source,asset["sha256"],source.suffix.lower()),
                      "preserve_video_timing":True,"approved_proof":{"package_sha256":proof["package_sha256"],
                          "fx_executed":receipt.get("fx_executed",[]),"spatial_inputs":receipt.get("spatial_inputs",[]),
                          "audio_controls_sha256":receipt.get("audio_controls_sha256"),"scene_coverage":receipt.get("scene_coverage"),"source_specialist_consumption":receipt.get("source_specialist_consumption"),"godot_input_consumption":receipt.get("godot_input_consumption")}})
    manifest={"schema":SCHEMA,"fps":int(fps),"width":1280,"height":720,"shots":shots,
              "audio":media(song,bed["sha256"],song.suffix.lower()),"transitions":requirements.get("transitions",[]),
              "seed":requirements.get("seed",302),"fx_lock_sha256":sha256(folder/"fx.lock.json"),
              "public_approved_cut":True}
    if stems:
        manifest["audio_stems"]=[row | media(path,row["source_sha256"],".wav") for path,row in stems]
    if captions:
        sidecar=captions[0].encode("utf-8")
        manifest["captions"]=captions[1] | media(sidecar,hashlib.sha256(sidecar).hexdigest(),".srt")
    if any(row[-1] for row in pictures) or any(row.get("usage")=="noncommercial_evaluation" for _,row in stems):
        manifest["usage"]="noncommercial_evaluation"
    data=json.dumps(manifest,sort_keys=True).encode()+b"\n"
    name=f"{prefix}/{hashlib.sha256(data).hexdigest()[:20]}.json"
    files[name]=data
    state=native_workspaces.stage_public(pid,files,explicit_approval=True)
    return {"manifest":name,"branch":state["branch"],"head":state["head"]}

def execute(job):
    pid=str(job["project"]);jid=str(job["id"])
    base.update_job(jid,status="running",started_at=base.now(),progress=10,
                    result="Rendering real source through canonical FXExecutor")
    current=production_project.status(pid)
    if not current.get("initialized") or current.get("stage") not in {"SHOT_PACKAGES_BUILT","SHOT_PROOFS_ACCEPTED","FX_LOCKED"}:
        raise RuntimeError("moving shot proof requires locked shot packages")
    mode=str(job.get("mode") or "still_fx")
    aid=str(job.get("asset_id") or "")
    shot_id=str(job.get("shot_id") or "")
    if not shot_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in shot_id):
        raise ValueError("safe shot id required")
    package_path=Path(current["project_dir"])/"shot_packages"/shot_id/"package.json"
    if not package_path.is_file():
        raise ValueError("shot package not found")
    package=json.loads(package_path.read_bytes())
    package_sha=sha256(package_path)
    script=json.loads((package_path.parents[2]/"SCRIPT.json").read_bytes())
    entry=package["script_entry"]
    fps=int(job.get("fps") or 24)
    if fps != script.get("target_fps") or round(float(job.get("seconds") or 3)*fps) != entry["end_frame"]-entry["start_frame"]+1:
        raise ValueError("shot proof must use the locked frame count and frame rate")
    record={"id":shot_id,"seconds":float(job.get("seconds") or 3),
            "start_frame":entry["start_frame"],"mode":mode,"fx_ids":job.get("fx_ids") or []}
    if job.get("camera_hold") is True:
        record["camera_hold"] = True
    for key in ("camera_move", "fx_regions"):
        if key in job:
            record[key] = job[key]
    preserve_video_timing=False
    usage=None
    if mode in {"still_fx","video_fx"}:
        with base.LOCK:
            asset=base.find_asset(aid)
            if not asset or asset.get("project")!=pid or asset.get("status")!="ready" or asset.get("creative_status")=="rejected":
                raise ValueError("source must be a ready, authorized project asset")
            if asset.get("kind") in {"research_workprint","runner_workprint","assembly_workprint"}:
                raise ValueError("a full workprint cannot be used as shot source media")
            if (asset.get("origin")=="generated" or asset.get("specialist_request_id")) and asset.get("creative_status")!="accepted":
                raise ValueError("review and accept the generated motion candidate before using it in a shot proof")
            asset=dict(asset)
        if asset.get("usage")=="noncommercial_evaluation" or (asset.get("generation") or {}).get("provider") == "flux-cpu":
            usage="noncommercial_evaluation"
        if not any(item.get("asset_id")==aid and item.get("sha256")==asset.get("sha256")
                   for item in package.get("media_evidence", [])):
            raise ValueError("source asset and hash must match the locked shot package")
        path=Path(asset["local_path"]).resolve()
        root=base.ASSET_ROOT.resolve()
        if root not in path.parents:
            raise RuntimeError("source asset escaped approved media root")
        if sha256(path)!=asset.get("sha256"):
            raise RuntimeError("source asset changed after ingestion")
        key="image" if mode=="still_fx" else "video"
        record[key]={"path":path.relative_to(root).as_posix(),"sha256":asset["sha256"]}
        preserve_video_timing=mode=="video_fx" and bool(asset.get("specialist_request_id"))
        evidence=specialist_jobs.approved_source(pid,asset)
        if evidence:record["source_specialist"]=evidence
        input_root=root
    elif mode=="godot":
        from render.illustration_stage import SCENE
        record["scene"]=str(job.get("scene") or SCENE)
        if record["scene"]!=SCENE and Path(record["scene"]).parts[:3]!=("projects",pid,"godot"):
            raise ValueError("select the reusable illustration stage or a project-scoped Godot scene")
        input_root=ROOT
    else:
        raise ValueError("unknown shot renderer")
    doc={"schema":SCHEMA,"width":int(job.get("width") or 640),
         "height":int(job.get("height") or 360),"fps":fps,
         "shots":[record],"human_visual_approval":False}
    music_path=package_path.parents[2]/"MUSIC_ANALYSIS.json"
    if music_path.is_file():
        audio_controls=json.loads(music_path.read_bytes()).get("audio_controls")
        if audio_controls:
            doc["audio_controls"]=audio_controls
    output=base.PROJECT_ROOT/pid/"rendered_shots"/shot_id/jid
    output.mkdir(parents=True,exist_ok=False)
    if mode=="godot" and aid:
        import godot_stage
        input_root,usage=godot_stage.bind(pid,job,record,package,output,fps=fps)
    elif mode=="godot" and (record["scene"].startswith("worlds/illustration-stage/") or job.get("depth_request") or job.get("mask_request") or job.get("model_options")):
        raise ValueError("native source-conditioned rendering requires a locked source asset")
    manifest=output/"source_manifest.json"
    manifest.write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
    manifest_load(manifest,input_root,scene_root=Path(current["engine_root"]))
    spatial={}
    for field, provider in (("depth_request","depth-anything"), ("mask_request","sam2")):
        if job.get(field) and mode!="godot":
            if mode!="still_fx":
                raise ValueError("reviewed spatial inputs can only be used on still proofs")
            spatial[provider]=specialist_jobs.approved_visual(pid,job[field],provider,record["image"]["sha256"])
    # New Studio shots must have a locked orchestration graph, including an explicit empty task list when no specialists apply.
    import scene_orchestration
    scene_orchestration._load(pid,shot_id)
    from general.reusable.tools.scene_coverage import draft, validate
    dispositions=job.get("capability_dispositions")
    if dispositions is None:
        plan_path=package_path.parents[2]/"SCENE_CAPABILITY_DISPOSITIONS.json"
        if plan_path.is_file():
            dispositions=json.loads(plan_path.read_text()).get(shot_id)
    coverage=draft(record,dispositions,spatial)
    validate(coverage,record,spatial)
    doc["scene_coverage"]={shot_id:coverage}
    manifest.write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
    receipt=render_one(doc,record,input_root,output,spatial=spatial,preserve_video_timing=preserve_video_timing,scene_root=Path(current["engine_root"]))
    movie=output/(shot_id+".mp4")
    if sha256(package_path)!=package_sha or sha256(movie)!=receipt["video_sha256"]:
        raise RuntimeError("shot package or render changed while rendering")
    asset_id=uuid.uuid4().hex[:12]
    folder=base.ASSET_ROOT/asset_id
    folder.mkdir(parents=True,exist_ok=False)
    dst=folder/(shot_id+".mp4")
    shutil.copyfile(movie,dst)
    metadata,_=base.ffprobe_metadata(dst)
    media={"id":asset_id,"project":pid,"filename":dst.name,
           "content_type":"video/mp4","size_bytes":dst.stat().st_size,
           "status":"ready","created_at":base.now(),"updated_at":base.now(),
           "folder":str(folder),"local_path":str(dst),"metadata":metadata,
           "sha256":sha256(dst),"source_url":f"/media/{asset_id}/{dst.name}",
           "thumbnail_url":None,"proxy_url":None,"review_frames":[],
           "qc":{"status":"unchecked"},"creative_status":"needs_review",
           "render_receipt":str(output/(shot_id+".receipt.json")),
           "render_shot_id":shot_id,"render_package_sha256":package_sha,
           "render_fx_ids":receipt.get("fx_executed", []),
           "render_receipt_sha256":sha256(output/(shot_id+".receipt.json")),"usage":usage}
    with base.LOCK:
        from general.reusable.tools.execution_ledger import record_coverage
        ledger_path=package_path.parents[2]/"PRODUCTION_EXECUTION_LEDGER.json"
        record_coverage(ledger_path,plan=coverage,shot=record,receipt=receipt,video=movie,spatial=spatial,project=pid)
        production_project._git_commit_paths(Path(current["engine_root"]),[ledger_path],"Record verified technical shot coverage")
        production_project._clear_guard_marker(Path(current["engine_root"]))
        base.STATE["assets"].append(media)
        base.STATE["assets"]=base.STATE["assets"][-base.MAX_ASSETS:]
        base.save_state()
    base.update_job(jid,status="complete",finished_at=base.now(),progress=100,
                    result="Technical video ready; Director approval pending; asset_id="+asset_id,
                    proof_asset_id=asset_id,receipt_sha256=receipt["video_sha256"])
    return {"asset":base.public_asset(media),"receipt":receipt}


def import_workprint(job):
    pid, jid, run_id=job["project"], job["id"], job["run_id"]
    branch=native_workspaces.status(pid)["branch"]
    base.update_job(jid,status="running",started_at=base.now(),progress=10,
                    result="Downloading and verifying the GitHub workprint")
    with tempfile.TemporaryDirectory(dir=base.PROJECT_ROOT/pid) as temp:
        staging=Path(temp)
        run=github_actions.download_workprint(branch,run_id,staging)
        receipt_path=staging/"render_receipt.json"
        receipt=json.loads(receipt_path.read_bytes())
        movie=staging/"godrender_review.mp4"
        movie_hash=sha256(movie)
        if (receipt.get("schema")!="godrender.film-receipt.v1"
                or receipt.get("status")!="TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING"
                or receipt.get("fixture") is not False
                or receipt.get("source_commit")!=run.get("head_sha")
                or receipt.get("production_complete") is not False
                or receipt.get("human_visual_approval") is not False
                or receipt.get("sha256")!=movie_hash or receipt.get("bytes")!=movie.stat().st_size
                or not receipt.get("shards") or not receipt.get("manifest_sha256")):
            raise ValueError("workprint receipt does not bind this film to the successful production run")
        metadata,info=base.ffprobe_metadata(movie)
        if not metadata.get("video_codec") or not metadata.get("duration_seconds"):
            raise ValueError("runner workprint does not contain playable video")
        video=next(stream for stream in info["streams"] if stream.get("codec_type")=="video")
        if int(video.get("nb_frames") or 0)!=receipt.get("frames_expected"):
            raise ValueError("runner workprint frame count differs from the receipt")
        ffmpeg=shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("FFmpeg is required to independently decode the runner workprint")
        decoded=subprocess.run([ffmpeg,"-v","error","-xerror","-i",str(movie),"-f","null","-"],
                               capture_output=True,text=True,timeout=1800,check=False)
        if decoded.returncode:
            raise RuntimeError("runner workprint could not be fully decoded: "+decoded.stderr[-600:])
        with base.LOCK:
            media=next((a for a in base.STATE["assets"] if a.get("project")==pid
                        and a.get("github_run_id")==run_id and a.get("sha256")==movie_hash
                        and Path(a.get("local_path","")).is_file()),None)
            if media is None:
                asset_id=uuid.uuid4().hex[:12]
                folder=base.ASSET_ROOT/asset_id
                folder.mkdir(parents=True,exist_ok=False)
                filename=f"github-workprint-{run_id}.mp4"
                destination=folder/filename
                shutil.move(movie,destination)
                shutil.move(receipt_path,folder/"render_receipt.json")
                media={"id":asset_id,"project":pid,"filename":filename,"kind":"runner_workprint",
                       "content_type":"video/mp4","folder":str(folder),"local_path":str(destination),
                       "size_bytes":destination.stat().st_size,"status":"ready","created_at":base.now(),
                       "updated_at":base.now(),"metadata":metadata,"source_url":f"/media/{asset_id}/{filename}",
                       "sha256":movie_hash,"github_run_id":run_id,"source_commit":run["head_sha"],
                       "receipt_sha256":sha256(folder/"render_receipt.json"),
                       "usage":receipt.get("usage"),
                       "qc":{"status":"unchecked"},"creative_status":"needs_review"}
                base.STATE["assets"].append(media)
                base.STATE["assets"]=base.STATE["assets"][-base.MAX_ASSETS:]
                base.save_state()
    base.update_job(jid,status="complete",finished_at=base.now(),progress=100,
                    result="Verified GitHub workprint available in Finish",workprint_asset_id=media["id"])
    return {"asset":base.public_asset(media), "drive_brain_status":brain_evidence.runner(pid, receipt, run_id)}
