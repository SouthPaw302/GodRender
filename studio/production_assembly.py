#!/usr/bin/env python3
"""Assemble accepted shot proofs into a verified production workprint."""
from __future__ import annotations
import hashlib,json,shutil,subprocess,tempfile,uuid
from pathlib import Path
import server as base
import production_project
import production_fx
import production_proofs
import specialist_audio
import specialist_captions
import specialist_jobs
import brain_evidence
from render.film_transitions import render_picture, transition_plan
from render.stem_mix import mix as mix_stems

def _read(path,default):
    try:return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:return default

def _write(path,payload):
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(payload,indent=2,sort_keys=True)+"\n",encoding="utf-8")
def _sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for c in iter(lambda:f.read(1024*1024),b""):h.update(c)
    return h.hexdigest()
def _project(pid):
    s=production_project.status(pid)
    if not s.get("initialized"):raise RuntimeError("production workspace is not initialized")
    return s,Path(s["engine_root"]),Path(s["project_dir"])
def _asset(asset_id):
    with base.LOCK:
        a=base.find_asset(str(asset_id))
        return dict(a) if a else None
def _probe(path):
    ffprobe=shutil.which("ffprobe")
    if not ffprobe:raise RuntimeError("FFprobe is required for assembly verification")
    p=subprocess.run([ffprobe,"-v","error","-show_format","-show_streams","-of","json",str(path)],capture_output=True,text=True,timeout=120,check=False)
    if p.returncode!=0:raise RuntimeError("FFprobe failed: "+str(p.stderr or p.stdout)[-800:])
    return json.loads(p.stdout)


def approved_pictures(pid, project_dir, entries, requirements):
    required = {item["id"]:set(item.get("shot_ids") or []) for item in requirements.get("effects", [])}
    seen = set()
    pictures = []
    for entry in entries:
        shot = entry["shot_id"]
        proof = _read(project_dir/"shot_proofs"/f"{shot}.json", {})
        if proof.get("creative_status") != "accepted" or not proof.get("technical_and_mode_checks_passed"):
            raise ValueError(f"accepted proof missing for {shot}")
        package_path=project_dir/"shot_packages"/shot/"package.json"
        if not package_path.is_file() or _sha(package_path) != proof.get("package_sha256"):
            raise ValueError(f"shot package changed after proof acceptance: {shot}")
        package = _read(package_path,{})
        binding = proof.get("proof_asset") or {}
        asset = _asset(binding.get("asset_id"))
        production_proofs.validate_proof_asset(asset,pid,shot,proof["package_sha256"])
        source=Path(asset.get("local_path") or "")
        if not source.is_file() or _sha(source) != binding.get("sha256") or asset["sha256"] != binding.get("sha256"):
            raise ValueError(f"proof asset hash mismatch for {shot}")
        evaluation = asset.get("usage") == "noncommercial_evaluation" or (asset.get("generation") or {}).get("provider") == "flux-cpu"
        for item in package.get("media_evidence", []):
            assigned = _asset(item.get("asset_id")) or {}
            generation = assigned.get("generation") or item.get("generation") or {}
            if assigned.get("creative_status") == "rejected" or (generation and assigned.get("creative_status") != "accepted"):
                raise ValueError(f"shot source approval is no longer current: {shot}")
            evaluation |= generation.get("provider") == "flux-cpu" or assigned.get("usage")=="noncommercial_evaluation" or item.get("usage")=="noncommercial_evaluation"
        receipt = {}
        if asset.get("render_receipt"):
            path=Path(asset["render_receipt"])
            if not path.is_file() or (proof.get("render_receipt_sha256") and _sha(path) != proof["render_receipt_sha256"]):
                raise ValueError(f"render receipt changed after approval: {shot}")
            receipt=_read(path,{})
            if receipt.get("video_sha256") != asset["sha256"] or receipt.get("shot") != shot:
                raise ValueError(f"render receipt did not produce the approved shot: {shot}")
            consumption=receipt.get("source_specialist_consumption")
            if consumption:
                from render.specialist_consumption import expected_source
                matching=[_asset(row.get("asset_id")) for row in package.get("media_evidence",[]) if row.get("sha256")==consumption.get("output_sha256")]
                if len(matching)!=1 or not matching[0]:raise ValueError("consumed specialist source no longer in shot package")
                source_binding=specialist_jobs.approved_source(pid,matching[0])
                if expected_source({"source_specialist":source_binding})!=consumption:raise ValueError("specialist source provenance changed")
            for spatial in receipt.get("spatial_inputs", []):
                _,live=specialist_jobs.approved_visual(pid,spatial["request_id"],spatial["provider"],receipt["source_sha256"])
                if live!=spatial:
                    raise ValueError(f"reviewed spatial inputs changed after rendering {shot}")
        effects = set(receipt.get("fx_executed", []))
        if effects - required.keys() or any(shot in targets and effect not in effects for effect, targets in required.items()):
            raise ValueError(f"rerender and review {shot} with its locked FX requirements")
        seen.update(effects)
        pictures.append((source,asset,proof,receipt,evaluation))
    if required.keys() - seen:
        raise ValueError("rerender and review shots using the missing locked FX: "+", ".join(sorted(required.keys()-seen)))
    return pictures


def assemble(pid,*,width:int=1280,height:int=720):
    current,engine,project_dir=_project(pid)
    if current.get("stage")!="FX_LOCKED":raise RuntimeError("assembly requires FX_LOCKED stage")
    state=_read(project_dir/"PROJECT_STATE.json",{})
    if not state.get("fx_lock_verified"):raise RuntimeError("FX lock is not verified")
    script=_read(project_dir/"SCRIPT.json",{});entries=script.get("entries") if isinstance(script.get("entries"),list) else []
    fps=float(script.get("target_fps") or 0);total_frames=int(script.get("total_frames") or 0)
    if not script.get("locked") or not entries or fps<=0 or total_frames<=0:raise RuntimeError("locked frame-followable SCRIPT.json is required")
    fx_lock=project_dir/"fx.lock.json"
    if not fx_lock.is_file():raise RuntimeError("verified fx.lock.json is missing")
    locked=production_fx.verify(pid)
    if not locked.get("ok"):raise RuntimeError("FX lock no longer matches its declared inputs")
    fx_lock_sha=locked["lock_sha256"]
    requirements=_read(project_dir/"FX_REQUIREMENTS.json",{})
    transitions=requirements.get("transitions",[])
    if any(not isinstance(item,dict) or not item.get("joins") for item in transitions):
        raise RuntimeError("assign each locked transition to a cut in Effects for this film")
    frame_counts=[(str(e["shot_id"]),int(e["end_frame"])-int(e["start_frame"])+1) for e in entries]
    joins=transition_plan(transitions,frame_counts)
    pictures=approved_pictures(pid,project_dir,entries,requirements)
    clips=[];inputs=[];evidence=[]
    for i,(e,(source,asset,proof,receipt,evaluation)) in enumerate(zip(entries,pictures)):
        shot=e["shot_id"]
        frames=int(e.get("end_frame"))-int(e.get("start_frame"))+1;duration=frames/fps
        measured=float((asset.get("metadata") or {}).get("duration_seconds") or 0)
        if measured+0.08<duration:raise RuntimeError(f"proof video for {shot} is too short: {measured:.3f}s < {duration:.3f}s")
        inputs += ["-i",str(source)]
        clips.append((i,duration));evidence.append({"shot_id":shot,"asset_id":asset.get("id"),"sha256":asset.get("sha256"),"duration_used_seconds":round(duration,6),"package_sha256":proof.get("package_sha256")})
        evidence[-1]["render_receipt"]=receipt
    music=_read(project_dir/"MUSIC_ANALYSIS.json",{});audio_asset=_asset(music.get("source_asset_id"))
    if not audio_asset or audio_asset.get("project")!=pid:raise RuntimeError("analyzed source audio asset is unavailable")
    audio_path=Path(audio_asset.get("local_path") or "")
    if not audio_path.is_file() or _sha(audio_path)!=audio_asset.get("sha256"):raise RuntimeError("analyzed source song is missing or changed")
    audio_index=len(entries);inputs += ["-i",str(audio_path)]
    vf=[]
    for i,duration in clips:
        vf.append(f"[{i}:v]trim=duration={duration:.6f},setpts=PTS-STARTPTS,fps={fps:.6f},scale={int(width)}:{int(height)}:force_original_aspect_ratio=decrease,pad={int(width)}:{int(height)}:(ow-iw)/2:(oh-ih)/2,format=yuv420p[v{i}]")
    vf.append("".join(f"[v{i}]" for i,_ in clips)+f"concat=n={len(clips)}:v=1:a=0[vout]")
    total_duration=total_frames/fps
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg:raise RuntimeError("FFmpeg is required for assembly")
    transitions_executed=[]
    mix_evidence=None
    plan=project_dir/specialist_audio.PLAN
    mix_plan_sha=_sha(plan) if plan.is_file() else None
    captions_plan=project_dir/specialist_captions.PLAN
    captions_plan_sha=_sha(captions_plan) if captions_plan.is_file() else None
    stems=specialist_audio.inputs(pid,project_dir,total_duration)
    captions=specialist_captions.track(pid,project_dir,total_duration)
    research = any(row.get("usage") == "noncommercial_evaluation" for _, row in stems) or any(row[-1] for row in pictures)
    filename = "research-workprint.mp4" if research else "assembly.mp4"
    out_id="assembly-"+uuid.uuid4().hex[:10];folder=base.ASSET_ROOT/out_id;folder.mkdir(parents=True,exist_ok=True);output=folder/filename
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        audio_input=audio_path
        if stems:
            source_hash=_sha(audio_path)
            if audio_asset.get("project")!=pid or source_hash!=audio_asset.get("sha256"):
                raise ValueError("mix requires the verified original song from this project")
            audio_input=Path(temp)/"specialist-mix.wav"
            peak=mix_stems(ffmpeg,audio_path,stems,total_duration,audio_input)
            mix_evidence={"plan_sha256":mix_plan_sha,"source_song_sha256":source_hash,"pcm_sha256":_sha(audio_input),
                          "sample_peak_dbfs":peak,"stems":[row for _,row in stems]}
            inputs[-1]=str(audio_input)
        cmd=[ffmpeg,"-y",*inputs,"-filter_complex",";".join(vf),"-map","[vout]","-map",f"{audio_index}:a:0","-t",f"{total_duration:.6f}","-c:v","libx264","-preset","medium","-crf","18","-c:a","aac","-b:a","192k","-movflags","+faststart",str(output)]
        if joins:
            prepared=[]
            for i,(shot_id,count) in enumerate(frame_counts):
                normalized=Path(temp)/f"{i}.mp4"
                normalize=[ffmpeg,"-v","error","-y","-i",inputs[2*i+1],"-filter_complex",
                           vf[i].replace(f"[{i}:v]","[0:v]"),"-map",f"[v{i}]","-frames:v",str(count),
                           "-an","-c:v","libx264","-preset","fast","-crf","15",str(normalized)]
                encoded=subprocess.run(normalize,capture_output=True,text=True,timeout=600,check=False)
                if encoded.returncode:raise RuntimeError(f"{shot_id}: could not normalize proof video: "+encoded.stderr[-1000:])
                prepared.append((shot_id,normalized,count))
            picture=Path(temp)/"picture.mp4"
            transitions_executed=render_picture(prepared,joins,width=int(width),height=int(height),fps=fps,
                                                output=picture,seed=requirements.get("seed",302))
            cmd=[ffmpeg,"-y","-i",str(picture),"-i",str(audio_input),"-map","0:v:0","-map","1:a:0",
                 "-t",f"{total_duration:.6f}","-c:v","copy","-c:a","aac","-b:a","192k",
                 "-movflags","+faststart",str(output)]
        if captions:
            sidecar=Path(temp)/"captions.srt"
            sidecar.write_text(captions[0],encoding="utf-8")
            first_map=cmd.index("-map")
            subtitle_index=2 if joins else len(entries)+1
            cmd[first_map:first_map]=["-i",str(sidecar)]
            cmd[-1:-1]=["-map",f"{subtitle_index}:s:0","-c:s","mov_text"]
        p=subprocess.run(cmd,capture_output=True,text=True,timeout=7200,check=False)
    if p.returncode!=0 or not output.is_file():raise RuntimeError("assembly render failed: "+str(p.stderr or p.stdout)[-2000:])
    info=_probe(output);fmt=info.get("format",{});streams=info.get("streams",[]);video=next((x for x in streams if x.get("codec_type")=="video"),{});audio=next((x for x in streams if x.get("codec_type")=="audio"),{})
    measured=float(fmt.get("duration") or 0)
    if abs(measured-total_duration)>max(0.15,2.0/fps):raise RuntimeError(f"assembly duration mismatch: {measured:.3f}s vs {total_duration:.3f}s")
    if not video or not audio:raise RuntimeError("assembly must contain both video and audio")
    if captions and not any(row.get("codec_type")=="subtitle" for row in streams):
        raise RuntimeError("approved captions are missing from the exported movie")
    if _sha(fx_lock)!=fx_lock_sha:raise RuntimeError("FX lock changed during assembly")
    if (_sha(plan) if plan.is_file() else None)!=mix_plan_sha:
        raise RuntimeError("specialist mix plan changed during assembly")
    if (_sha(captions_plan) if captions_plan.is_file() else None)!=captions_plan_sha:
        raise RuntimeError("caption placement changed during assembly")
    if _sha(audio_path)!=audio_asset["sha256"]:
        raise RuntimeError("original song bytes changed during assembly")
    digest=_sha(output);metadata={"duration_seconds":round(measured,3),"format":fmt.get("format_name"),"size_bytes":output.stat().st_size,"video_codec":video.get("codec_name"),"width":video.get("width"),"height":video.get("height"),"fps":video.get("avg_frame_rate"),"audio_codec":audio.get("codec_name"),"sample_rate":audio.get("sample_rate"),"channels":audio.get("channels")}
    asset={"id":out_id,"project":pid,"filename":filename,"folder":str(folder),"local_path":str(output),"content_type":"video/mp4","size_bytes":output.stat().st_size,"status":"ready","created_at":base.now(),"updated_at":base.now(),"metadata":metadata,"sha256":digest,"source_url":f"/media/{out_id}/{filename}","thumbnail_url":None,"proxy_url":None,"review_frames":[],"qc":{"status":"pass","kind":"assembly_probe"},"origin":"rendered","kind":"research_workprint" if research else "assembly_workprint","role":"noncommercial_evaluation" if research else "production_assembly"}
    assembly={"schema":"godrender.assembly.v1","output_asset_id":out_id,"output_uri":f"godrender://asset/{out_id}","sha256":digest,"duration_seconds":round(measured,6),"target_frames":total_frames,"target_fps":fps,"size":[video.get("width"),video.get("height")],"video_codec":video.get("codec_name"),"audio_codec":audio.get("codec_name"),"source_audio_asset_id":audio_asset.get("id"),"fx_lock_sha256":_sha(fx_lock),"shot_evidence":evidence,"qc":{"decode_probe":"PASS","duration_match":"PASS","video_present":True,"audio_present":True},"assembled_at":base.now()}
    assembly["transitions_executed"]=transitions_executed
    assembly["source_audio_sha256"]=audio_asset["sha256"]
    if mix_evidence:assembly["specialist_mix"]=mix_evidence
    if captions:assembly["captions"]=captions[1]
    from render.film_consumption import reconcile
    from general.reusable.tools.execution_ledger import record_film_consumption
    assembly["film_consumption"]=reconcile(video=output,shots=[row[3] for row in pictures],stems=[row for _,row in stems],captions=captions[1] if captions else None,audio_present=bool(audio),subtitle_present=bool(captions))
    import scene_orchestration
    assembly["orchestration_consumption"]=scene_orchestration.verify_film(pid,assembly["film_consumption"])
    ledger_path=project_dir/"PRODUCTION_EXECUTION_LEDGER.json"
    with base.LOCK:
        record_film_consumption(ledger_path,assembly["film_consumption"],output,project=pid)
    if research:
        _write(folder/"research_receipt.json", assembly | {"schema":"godrender.research-workprint.v1",
                                                          "usage":"noncommercial_evaluation"})
    with base.LOCK:
        base.STATE["assets"].append(asset);base.STATE["assets"]=base.STATE["assets"][-base.MAX_ASSETS:];base.save_state()
    if research:
        production_project._git_commit_paths(engine,[ledger_path],"Record research assembly consumption evidence")
        production_project._clear_guard_marker(engine)
        return {**status(pid), "research_workprint":True, "asset":base.public_asset(asset)}
    from native_workspaces import status as native_status
    assembly["source_sha"]=native_status(pid).get("head")
    assembly["engine_sha"]=current.get("main_commit")
    assembly_path=project_dir/"ASSEMBLY.json";_write(assembly_path,assembly);state["assembly_complete"]=True;state["assembly_asset_id"]=out_id;state["assembly_sha256"]=digest;_write(project_dir/"PROJECT_STATE.json",state)
    commit=production_project._git_commit_paths(engine,[assembly_path,project_dir/"PROJECT_STATE.json",ledger_path],"Record verified production assembly");production_project._clear_guard_marker(engine)
    brain_status = brain_evidence.assembly(pid, assembly)
    return {**status(pid),"commit":commit,"asset":base.public_asset(asset),"drive_brain_status":brain_status}
def status(pid):
    current,_engine,project_dir=_project(pid);assembly=_read(project_dir/"ASSEMBLY.json",{});state=_read(project_dir/"PROJECT_STATE.json",{});asset=_asset(assembly.get("output_asset_id")) if assembly else None
    valid=bool(asset and Path(asset.get("local_path") or "").is_file() and asset.get("sha256")==assembly.get("sha256")) if assembly else False
    return {**current,"assembly_complete":bool(state.get("assembly_complete")) and valid,"assembly":assembly,"asset":base.public_asset(asset) if asset else None,"output_present":valid}
