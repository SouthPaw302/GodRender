#!/usr/bin/env python3
"""GodRender authenticated-source shot renderer and parallel assembly.
Technical workprints are NEVER human-approved masters.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT  # GodRender source root is sole executable FX authority
sys.path.insert(0, str(CANONICAL))
from render.film_transitions import render_picture, transition_plan
from render.timeline_inputs import clock, controls, sample
from render.stem_mix import mix as mix_stems
from render import shot_framing
SCHEMA = "godrender.production.v1"

def current_godrender_commit():
    """Bind processing receipts to exact native GodRender execution source."""
    result=subprocess.run(["git","-C",str(ROOT),"rev-parse","HEAD"],
                          capture_output=True,text=True,timeout=10,check=False)
    sha=result.stdout.strip()
    if result.returncode != 0 or len(sha)!=40 or any(c not in "0123456789abcdef" for c in sha):
        raise RuntimeError("cannot attest GodRender source revision")
    return sha

def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()

def within(root, relative):
    root = Path(root).resolve()
    p = (root / str(relative)).resolve()
    if p == root or root not in p.parents or p.is_symlink():
        raise ValueError("path outside authorized input root")
    return p

def godot_scene(scene, source_root=ROOT):
    parts = Path(str(scene)).parts
    if (len(parts) < 4 or parts[0] not in {"projects", "worlds"} or parts[2] != "godot"
            or ".." in parts or Path(str(scene)).suffix != ".tscn"):
        raise ValueError("Godot scene must be under a native project or world's godot directory")
    project = within(source_root, Path(*parts[:3]))
    path = within(project, Path(*parts[3:]))
    if not path.is_file() or not (project/"project.godot").is_file():
        raise ValueError("native Godot project or scene is missing")
    return project, path

def manifest_load(path, input_root, *, scene_root=ROOT):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError("unknown manifest schema")
    fps, w, h = int(data.get("fps", 0)), int(data.get("width", 0)), int(data.get("height", 0))
    if fps < 1 or fps > 60 or w < 32 or h < 32 or w > 1920 or h > 1080:
        raise ValueError("unsupported film dimensions/fps")
    shots = data.get("shots")
    controls(data.get("audio_controls"))
    if not isinstance(shots, list) or not shots or len(shots) > 150:
        raise ValueError("film requires 1..150 shots")
    seen = set()
    for shot in shots:
        clock(shot, fps)
        name = str(shot.get("id") or "")
        if not name or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name) or name in seen:
            raise ValueError("unsafe or duplicate shot id")
        seen.add(name)
        if not 0.3 <= float(shot.get("seconds", 0)) <= 30.0:
            raise ValueError("individual shot must be 0.3..30 seconds")
        if shot.get("mode") not in {"still_fx", "video_fx", "godot"}:
            raise ValueError("unsupported shot mode; never silently substitute renderer")
        if shot.get("camera_hold", False) is not False and (shot.get("camera_hold") is not True or shot["mode"] != "still_fx"):
            raise ValueError("camera hold requires an explicitly selected still shot")
        if shot["mode"] in {"still_fx", "video_fx"}:
            key = "image" if shot["mode"] == "still_fx" else "video"
            media = shot.get(key) or {}
            path = within(input_root, media.get("path", ""))
            if not path.is_file() or len(str(media.get("sha256", ""))) != 64 or sha256(path) != media["sha256"]:
                raise ValueError("missing or hash-mismatched source for " + name)
        if shot["mode"] == "godot":
            godot_scene(shot.get("scene", ""),scene_root)
        effects = shot.get("fx_ids", [])
        if not isinstance(effects, list) or len(effects) > 12 or not all(isinstance(x, str) for x in effects):
            raise ValueError("invalid FX list")
        shot_framing.validate(shot)
    if data.get("audio"):
        rec = data["audio"]
        path = within(input_root, rec.get("path", ""))
        if not path.is_file() or sha256(path) != rec.get("sha256"):
            raise ValueError("music source hash mismatch")
    for item in manifest_assets(data):
        asset=within(input_root,item["path"])
        if not asset.is_file() or sha256(asset) != item["sha256"]:
            raise ValueError("render input does not match its approved hash")
    if data.get("audio_stems") and not data.get("audio"):
        raise ValueError("stem mix requires the original song")
    transition_plan(data.get("transitions", []),
                    [(shot["id"], round(float(shot["seconds"])*fps)) for shot in shots])
    return data


def manifest_assets(data):
    """Enumerate the same exact media for staging and on-runner validation."""
    for key in ("audio", "captions"):
        if data.get(key):
            yield data[key]
    for item in data.get("audio_stems", []):
        if type(item.get("start_ms")) is not int or item["start_ms"] < 0 or type(item.get("gain_db")) not in {int,float} or not -40 <= item["gain_db"] <= 0:
            raise ValueError("invalid stem cue or gain")
        yield item
    for shot in data["shots"]:
        if shot.get("image") or shot.get("video"):
            yield shot.get("image") or shot["video"]
        for record in shot.get("spatial", {}).values():
            yield record
        for record in shot.get("godot_inputs",{}).values():
            yield record

def check_fx(effects):
    from general.reusable.fx_v2.executor import FXExecutor
    fx = FXExecutor(consumer="godrender_parallel_shot")
    for e in effects:
        rec = fx._rec(e)  # approved gate; refuses missing/unpromoted registry entry
        if (rec.get("implementation") or {}).get("kind") == "runtime_transition":
            raise ValueError("transition FX cannot run as per-frame FX: " + e)
    return fx

def render_one(data, shot, input_root, out, *, spatial=None, preserve_video_timing=False, scene_root=ROOT):
    import cv2
    import numpy as np
    from general.reusable.fx_v2.runtime import FXContext
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    fps, width, height = int(data["fps"]), int(data["width"]), int(data["height"])
    if spatial is None and shot.get("spatial"):
        spatial={provider:(within(input_root,item["path"]),item["receipt"]) for provider,item in shot["spatial"].items()}
        if any(row[1].get("provider") != provider or row[1].get("source_sha256") != (shot.get("image") or {}).get("sha256") for provider,row in spatial.items()):
            raise ValueError("spatial evidence must match its provider and the exact source still")
    preserve_video_timing = preserve_video_timing or shot.get("preserve_video_timing") is True
    timeline = controls(data.get("audio_controls"))
    start = clock(shot, fps)
    total = max(1, round(float(shot["seconds"]) * fps))
    effects = shot.get("fx_ids", [])
    fx = check_fx(effects)
    mode = shot["mode"]
    camera_hold = shot.get("camera_hold") is True and mode == "still_fx"
    move = shot.get("camera_move")
    regions = shot.get("fx_regions", {})
    shot_framing.validate(shot)
    spatial_move = None
    if spatial and camera_hold:
        raise ValueError("a camera hold cannot claim consumption of spatial camera inputs")
    if spatial and mode != "still_fx":
        raise ValueError("spatial inputs require an approved still")
    capture = None
    source_fps = None
    temp_godot = None
    bound_receipt=None;bound_spatial=[];native_changed=0;native_first=None
    coverage = (data.get("scene_coverage") or {}).get(shot["id"])
    if coverage is not None:
        from general.reusable.tools.scene_coverage import validate
        validate(coverage,shot,spatial)
    from render.specialist_consumption import verify_source
    source_evidence=verify_source(shot,input_root)
    if mode == "still_fx":
        src = within(input_root, shot["image"]["path"])
        source = cv2.imread(str(src), cv2.IMREAD_COLOR)
        if source is None:
            raise RuntimeError("cannot decode input still image")
        if spatial:
            from render.spatial_evidence import prepare
            spatial_move = prepare(source, spatial)
    elif mode == "video_fx":
        src = within(input_root, shot["video"]["path"])
        capture = cv2.VideoCapture(str(src))
        if not capture.isOpened():
            raise RuntimeError("cannot decode source video")
        if preserve_video_timing:
            source_fps = capture.get(cv2.CAP_PROP_FPS)
            source_frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
            if (not math.isfinite(source_fps) or source_fps <= 0
                    or not math.isfinite(source_frames) or total * source_fps > source_frames * fps):
                capture.release()
                raise ValueError("the generated clip is shorter than the locked shot at the delivery frame rate")
        source = None
    else:
        if not shutil.which("godot") or not shutil.which("xvfb-run"):
            raise RuntimeError("Godot graphical software renderer is absent; refusing silent still fallback")
        import tempfile
        temp_godot = tempfile.TemporaryDirectory()
        project, scene = godot_scene(shot["scene"],scene_root)
        target = Path(temp_godot.name) / "godot.avi"
        env={**os.environ,"LIBGL_ALWAYS_SOFTWARE":"1"}
        if shot.get("godot_inputs"):
            from render.native_scene_inputs import prepare,verify
            config_path,bound_config,bound_spatial=prepare(shot,input_root,target.parent)
            consumed=target.parent/"scene_consumption.json"
            env.update(GODRENDER_SCENE_CONFIG=str(config_path),GODRENDER_SCENE_RECEIPT=str(consumed))
        cmd = ["xvfb-run","-a","-s","-screen 0 1920x1080x24","godot", "--rendering-method","gl_compatibility","--path", str(project), "--write-movie", str(target),
               "--fixed-fps", str(fps), "--quit-after", str(total), str(scene)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False, env=env)
        if result.returncode or not target.is_file():
            raise RuntimeError("Godot movie render failed: " + (result.stderr or result.stdout)[-1300:])
        if shot.get("godot_inputs"):
            bound_receipt=verify(bound_config,consumed)
        capture = cv2.VideoCapture(str(target))
        if not capture.isOpened():
            raise RuntimeError("Godot produced unreadable movie")
        source = None
    result_path = out / f"{shot['id']}.mp4"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
           "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264",
           "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(result_path)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    nonidentical = 0
    first_frame = None
    source_index = -1
    decoded = None
    try:
        for i in range(total):
            if capture:
                required_index = math.floor(i * source_fps / fps) if source_fps else i
                while source_index < required_index:
                    read_ok, decoded = capture.read()
                    if not read_ok:
                        raise RuntimeError(f"missing input frame {required_index} for frame {i}/{total} from {mode}")
                    source_index += 1
                frame = decoded.copy()
                if mode=="godot":
                    if native_first is None:native_first=frame.copy()
                    elif np.mean(cv2.absdiff(native_first,frame))>.25:native_changed+=1
            elif camera_hold:
                frame = source.copy()
            elif move:
                h, w = source.shape[:2]
                zoom, x, y = shot_framing.camera(move, i, total, w, h)
                if spatial_move:
                    frame=spatial_move(source,x+w*(zoom-1)/2,y+h*(zoom-1)/2,zoom)
                else:
                    frame = cv2.warpAffine(source, np.float32([[zoom, 0, x], [0, zoom, y]]), (w, h),
                                           flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            else:
                frame = source.copy()
                # Bounded camera movement; a user source never gets replaced by a generated scene.
                zoom = 1.015 + 0.013 * math.sin(i / max(total, 1) * math.pi)
                tx = 1.5 * math.sin(2 * math.pi * i / max(total, 1))
                ty = 1.0 * math.cos(2 * math.pi * i / max(total, 1))
                if spatial_move:
                    frame = spatial_move(frame, tx, ty, zoom)
                else:
                    M = np.float32([[zoom, 0, tx - frame.shape[1] * (zoom - 1) / 2],
                                    [0, zoom, ty - frame.shape[0] * (zoom - 1) / 2]])
                    frame = cv2.warpAffine(frame, M, (frame.shape[1], frame.shape[0]),
                                           flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT101)
            if shot.get("approved_proof"):
                scale=min(width/frame.shape[1],height/frame.shape[0])
                dims=tuple(max(2,round(value*scale/2)*2) for value in (frame.shape[1],frame.shape[0]))
                resized=cv2.resize(frame,dims,interpolation=cv2.INTER_LINEAR)
                left,top=(width-dims[0])//2,(height-dims[1])//2
                frame=cv2.copyMakeBorder(resized,top,height-dims[1]-top,left,width-dims[0]-left,cv2.BORDER_CONSTANT)
            else:
                frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_LINEAR)
            energy, transient = sample(timeline, start+i/fps, (float(shot.get("energy", .45)), float(shot.get("transient", .2))))
            ctx = FXContext(t=i/fps, duration=total/fps, frame_index=i, fps=fps, energy=energy, transient=transient)
            for effect in effects:
                frame = (shot_framing.region_apply(fx, effect, frame, ctx, regions[effect])
                         if effect in regions else fx.apply_frame(effect, frame, ctx))
            if not isinstance(frame, np.ndarray) or frame.shape != (height,width,3):
                raise RuntimeError("FX returned invalid picture shape")
            if first_frame is None:
                first_frame = frame.copy()
            elif np.mean(cv2.absdiff(first_frame, frame)) > 0.25:
                nonidentical += 1
            p.stdin.write(frame.astype("uint8").tobytes())
        p.stdin.close()
        error = p.stderr.read().decode("utf-8", "replace")
        if p.wait(timeout=90) or not result_path.is_file():
            raise RuntimeError("ffmpeg encoding failed: " + error[-900:])
    except Exception:
        if p.stdin and not p.stdin.closed:
            p.stdin.close()
        p.kill()
        p.wait()
        raise
    finally:
        p.stderr.close()
        if capture:
            capture.release()
        if temp_godot:
            temp_godot.cleanup()
    if total > 4 and nonidentical == 0 and not (camera_hold and not effects):
        raise RuntimeError("shot frames are static: moving-scene requirement failed")
    receipt = {"schema":"godrender.shot-receipt.v1","status":"TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING",
               "human_approval":False,"shot":shot["id"],"mode":mode,"frames":total,
               "nonidentical_frames":nonidentical,"fx_executed":effects,
               "video":result_path.name,"video_sha256":sha256(result_path),
               "source_sha256":(shot.get("image") or shot.get("video") or {}).get("sha256"),
               "source_main_sha":current_godrender_commit(),
               "manifest_sha256":manifest_digest(data),"shot_sha256":manifest_digest(shot)}
    if mode=="godot":
        if native_changed==0:raise RuntimeError("Godot supplied no independent graphical motion before post FX")
        receipt["godot_graphical_output"] = True
        receipt["godot_pre_fx_moving_frames"]=native_changed
        if bound_receipt:
            receipt["godot_input_consumption"]=bound_receipt
            receipt["source_sha256"]=bound_receipt["loaded_textures"]["source"]
            receipt["spatial_inputs"]=bound_spatial
            if shot.get("model_choice") is not None:receipt["model_choice"]=shot["model_choice"]
    if source_evidence:
        receipt["source_specialist_consumption"]=source_evidence
        if source_evidence.get("usage"):receipt["usage"]=source_evidence["usage"]
    if camera_hold:
        receipt["camera"] = "hold"
    if move:
        receipt["camera_move"] = move
    if regions:
        receipt["fx_regions"] = regions
    if spatial:
        receipt["spatial_inputs"] = [value[1] for value in spatial.values()]
    if source_fps:
        receipt["source_video_timing"] = {"fps": source_fps, "decoded_frames": source_index + 1}
    if timeline:
        receipt["audio_controls_sha256"] = manifest_digest(data["audio_controls"])
    if shot.get("approved_proof"):
        receipt["approved_proof"]=shot["approved_proof"]
    if coverage is not None:
        from general.reusable.tools.scene_coverage import receipt as coverage_receipt
        receipt["scene_coverage"] = coverage_receipt(coverage,shot,receipt,spatial)
    if coverage is not None:
        from general.reusable.tools.execution_ledger import record_coverage
        record_coverage(out/"PRODUCTION_EXECUTION_LEDGER.json",plan=coverage,shot=shot,receipt=receipt,video=result_path,spatial=spatial)
    (out/f"{shot['id']}.receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    return receipt

def plan(data, output):
    chunks=[{"shot_id":shot["id"],"index":i,"mode":shot["mode"]} for i,shot in enumerate(data["shots"])]
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    Path(output).write_text(json.dumps({"include":chunks},sort_keys=True)+"\n")
    return {"include":chunks}

def verify_shard(data, shot, rec, video, source_commit):
    """Require the same immutable production input on every fan-out worker."""
    name = shot["id"]
    expected = {"schema": "godrender.shot-receipt.v1",
                "shot": name, "mode": shot["mode"], "video": name + ".mp4",
                "source_main_sha": source_commit,
                "manifest_sha256": manifest_digest(data),
                "shot_sha256": manifest_digest(shot),
                "frames": max(1, round(float(shot["seconds"]) * int(data["fps"]))),
                "fx_executed": shot.get("fx_ids", []),
                "status": "TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING"}
    if not isinstance(rec, dict) or any(rec.get(k) != v for k, v in expected.items()):
        raise RuntimeError("foreign or stale shard lineage: " + name)
    if rec.get("human_approval") is not False or sha256(video) != rec.get("video_sha256"):
        raise RuntimeError("unverified or creative-claimed shard " + name)
    if shot["mode"] in {"still_fx", "video_fx"}:
        source = shot["image" if shot["mode"] == "still_fx" else "video"]
        if rec.get("source_sha256") != source["sha256"]:
            raise RuntimeError("shard source mismatch: " + name)
    return rec

def assemble(data, input_root, shards, target):
    shards=Path(shards); target=Path(target);target.mkdir(parents=True,exist_ok=True)
    concat=target/"concat.txt"
    lines=[]
    checked=[]
    clips=[]
    source_commit=current_godrender_commit()
    expected_ids={shot["id"] for shot in data["shots"]}
    actual_ids={path.name for path in shards.iterdir() if path.is_dir()}
    if actual_ids != expected_ids:
        raise RuntimeError("incomplete or foreign shard coverage: missing="+str(sorted(expected_ids-actual_ids))+" extra="+str(sorted(actual_ids-expected_ids)))
    for shot in data["shots"]:
        name=shot["id"]
        video=shards/name/(name+".mp4")
        receipt_path=shards/name/(name+".receipt.json")
        if not video.is_file() or not receipt_path.is_file():
            raise RuntimeError("missing verified shard "+name)
        rec=json.loads(receipt_path.read_text())
        verify_shard(data,shot,rec,video,source_commit)
        coverage=(data.get("scene_coverage") or {}).get(name)
        if coverage is not None:
            from general.reusable.tools.scene_coverage import receipt as coverage_receipt
            if rec.get("scene_coverage")!=coverage_receipt(coverage,shot,rec):
                raise RuntimeError("scene coverage receipt mismatch: "+name)
        lines.append("file '"+str(video.resolve()).replace("'","'\\''")+"'")
        checked.append(rec)
        clips.append((name, video, rec["frames"]))
    concat.write_text("\n".join(lines)+"\n")
    output=target/"godrender_review.mp4"
    cmd=["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y",
         "-f","concat","-safe","0","-i",str(concat)]
    transitions=transition_plan(data.get("transitions", []), [(name, count) for name, _, count in clips])
    executed_transitions=[]
    if transitions:
        picture=target/"transition_picture.mp4"
        executed_transitions=render_picture(clips,transitions,width=data["width"],height=data["height"],
                                            fps=data["fps"],output=picture,seed=data.get("seed",302))
        cmd=cmd[:6]+["-i",str(picture)]
    mix_evidence=None
    if data.get("audio"):
        audio=within(input_root,data["audio"]["path"])
        if data.get("audio_stems"):
            stems=[(within(input_root,row["path"]),row) for row in data["audio_stems"]]
            from tempfile import TemporaryDirectory
            with TemporaryDirectory(dir=target) as temp:
                pcm=Path(temp)/"mix.wav"
                peak=mix_stems("ffmpeg",audio,stems,sum(r["frames"] for r in checked)/data["fps"],pcm)
                # The encoded audio is an assembly input, not a published sidecar.
                audio=target/".mixed-audio.m4a"
                subprocess.run(["ffmpeg","-v","error","-y","-i",str(pcm),"-c:a","aac",str(audio)],check=True,timeout=120)
            mix_evidence={"stems":data["audio_stems"],"sample_peak_dbfs":peak}
        cmd += ["-i",str(audio)]
        if data.get("captions"):
            cmd += ["-i",str(within(input_root,data["captions"]["path"]))]
        cmd += ["-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","copy" if mix_evidence else "aac",
                "-t",f'{sum(r["frames"] for r in checked)/data["fps"]:.6f}']
        if data.get("captions"):
            cmd += ["-map","2:s:0","-c:s","mov_text"]
    else:
        cmd += ["-c:v","copy","-an"]
    cmd += ["-movflags","+faststart",str(output)]
    proc=subprocess.run(cmd,capture_output=True,text=True,timeout=120,check=False)
    if mix_evidence:
        audio.unlink(missing_ok=True)
    if proc.returncode or not output.is_file() or output.stat().st_size < 1024:
        raise RuntimeError("film assembly failed: "+proc.stderr[-1200:])
    receipt={"schema":"godrender.film-receipt.v1","status":"TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING",
             "production_complete":False,"human_visual_approval":False,"source_type":"pinned_manifest",
             "sha256":sha256(output),"bytes":output.stat().st_size,
             "frames_expected":sum(r["frames"] for r in checked),
             "shards":checked,"audio_sha256":(data.get("audio") or {}).get("sha256"),
             "source_commit":source_commit,"manifest_sha256":manifest_digest(data),
             "fixture":data.get("fixture", False),"transitions_executed":executed_transitions}
    if mix_evidence:receipt["specialist_mix"]=mix_evidence
    if data.get("captions"):receipt["captions"]=data["captions"]
    from render.film_consumption import reconcile
    from general.reusable.tools.execution_ledger import record_film_consumption
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(output)],timeout=30))
    kinds={s.get("codec_type") for s in probe.get("streams",[])}
    receipt["film_consumption"]=reconcile(video=output,shots=checked,stems=data.get("audio_stems"),captions=data.get("captions"),audio_present="audio" in kinds,subtitle_present="subtitle" in kinds)
    record_film_consumption(target/"PRODUCTION_EXECUTION_LEDGER.json",receipt["film_consumption"],output)
    if data.get("usage") == "noncommercial_evaluation":receipt["usage"]=data["usage"]
    (target/"render_receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    (target/"BRAIN_OUTBOX.json").write_text(json.dumps({"schema":"godrender.brain-proof.v1","film_receipt":receipt,"publication":"PENDING_VERIFIED_DRIVE_CREDENTIALS"},indent=2)+"\n")
    return receipt

def manifest_digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def fixture(root,manifest):
    """Produces synthetic *technical* media; never promote as actual song assets."""
    import cv2
    import numpy as np
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    image=np.zeros((360,640,3),dtype=np.uint8)
    for y in range(360):
        image[y,:,:]=[min(255,40+y//3),min(255,60+y//4),min(255,85+y//6)]
    cv2.circle(image,(430,90),40,(95,185,240),-1)
    cv2.rectangle(image,(100,180),(330,320),(30,115,75),-1)
    shot=root/"scene.png"
    cv2.imwrite(str(shot),image)
    audio=root/"music.wav"; rate=22050
    import struct
    with wave.open(str(audio),"wb") as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate)
        f.writeframes(b"".join(struct.pack("<h",int(12000*math.sin(2*math.pi*220*i/rate))) for i in range(rate*4)))
    data={"schema":SCHEMA,"fps":24,"width":640,"height":360,
          "audio":{"path":audio.name,"sha256":sha256(audio)},
          "shots":[{"id":"s01","seconds":2,"mode":"still_fx","image":{"path":shot.name,"sha256":sha256(shot)},"fx_ids":["FX2-ATM-001"]},
                   {"id":"s02","seconds":2,"mode":"still_fx","image":{"path":shot.name,"sha256":sha256(shot)},"fx_ids":["FX2-LIGHT-001"]}],
          "human_visual_approval":False,"fixture":True}
    Path(manifest).write_text(json.dumps(data,indent=2)+"\n")
    return data

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="command",required=True)
    f=sub.add_parser("fixture"); f.add_argument("--root",required=True);f.add_argument("--manifest",required=True)
    for name in ("plan","shot","assemble"):
        a=sub.add_parser(name);a.add_argument("--manifest",required=True);a.add_argument("--input-root",required=True)
        if name=="plan":a.add_argument("--output",required=True)
        if name=="shot":a.add_argument("--shot-id",required=True);a.add_argument("--out",required=True)
        if name=="assemble":a.add_argument("--shards",required=True);a.add_argument("--out",required=True)
    a=p.parse_args()
    if a.command=="fixture":
        result=fixture(a.root,a.manifest)
    else:
        d=manifest_load(a.manifest,a.input_root)
        if a.command=="plan":result=plan(d,a.output)
        elif a.command=="shot":
            shot=next((x for x in d["shots"] if x["id"]==a.shot_id),None)
            if shot is None:raise ValueError("unknown shot id")
            result=render_one(d,shot,a.input_root,a.out)
        else:result=assemble(d,a.input_root,a.shards,a.out)
    print(json.dumps(result,indent=2))

if __name__=="__main__":
    main()
