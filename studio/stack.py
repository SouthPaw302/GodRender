#!/usr/bin/env python3
"""GodRender browser Studio runtime (legacy internal API contracts retained)."""
from __future__ import annotations
import json,os,queue,shutil,threading
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import server as base
import storage
from private_chat import PrivateChat
import project_consult
import brain_evidence
import tool_api
import operating_tools
import harness_tools
import remote_bridge
import production_analysis
import production_assembly
import production_render
import production_project
from core_adapter import CORE

WORKER_COUNT=max(1,int(os.environ.get("GODRENDER_WORKERS","2")))
JOB_QUEUE:queue.Queue[dict]=queue.Queue()
def all_tool_schemas():return tool_api.schemas()+operating_tools.schemas()+harness_tools.schemas()

def sync_project_job(job):
    pid=job["project"];base.update_job(job["id"],status="running",started_at=base.now(),progress=5)
    with base.LOCK:assets=[dict(a) for a in base.STATE["assets"] if a.get("project")==pid]
    def progress(index,total,name):base.update_job(job["id"],progress=10 if total<=0 else min(95,10+int(index/total*85)),result=f"Uploading {name} · {index}/{total}")
    try:
        manifest=storage.sync_project(pid,assets,base.PROJECT_ROOT,progress=progress);base.update_job(job["id"],status="complete",progress=100,result=f"External sync complete · {len(manifest['objects'])} objects",finished_at=base.now())
    except Exception:
        raise

def _capture_music_authority(pid):
    try:
        s=production_project.status(pid);project_dir=Path(s.get("project_dir") or "")
        music=production_analysis._read_json(project_dir/"MUSIC_ANALYSIS.json",{}) if project_dir.is_dir() else {}
        lyrics=music.get("lyrics") if isinstance(music.get("lyrics"),dict) else None
        genre=music.get("genre") if isinstance(music.get("genre"),dict) else None
        state=production_analysis._read_json(project_dir/"PROJECT_STATE.json",{}) if project_dir.is_dir() else {}
        if not state.get("lyrics_status_resolved") and not state.get("genre_authority_resolved"):return None
        return {"lyrics":dict(lyrics) if lyrics else None,"genre":dict(genre) if genre else None,"lyrics_status_resolved":bool(state.get("lyrics_status_resolved")),"genre_authority_resolved":bool(state.get("genre_authority_resolved"))}
    except Exception:return None

def _restore_music_authority(pid,preserved):
    if not preserved:return
    s=production_project.status(pid);engine=Path(s["engine_root"]);project_dir=Path(s["project_dir"]);music_path=project_dir/"MUSIC_ANALYSIS.json";state_path=project_dir/"PROJECT_STATE.json"
    music=production_analysis._read_json(music_path,{})
    if preserved.get("lyrics"):music["lyrics"]=preserved["lyrics"]
    if preserved.get("genre"):music["genre"]=preserved["genre"]
    production_analysis._write_json(music_path,music)
    state=production_analysis._read_json(state_path,{})
    if preserved.get("lyrics_status_resolved"):state["lyrics_status_resolved"]=True
    if preserved.get("genre_authority_resolved"):state["genre_authority_resolved"]=True
    production_analysis._write_json(state_path,state)
    production_project._git_commit_paths(engine,[music_path,state_path],"Preserve explicit music authority after signal analysis")
    production_project._clear_guard_marker(engine)

def analyze_production_job(job):
    pid=job["project"];base.update_job(job["id"],status="running",started_at=base.now(),progress=5,result="Starting canonical reference analysis…")
    def progress(index,total,message):base.update_job(job["id"],progress=min(90,10+int(index/max(1,total)*75)),result=message[:600])
    preserved=_capture_music_authority(pid)
    result=production_analysis.analyze_project(pid,progress=progress)
    _restore_music_authority(pid,preserved)
    if preserved:
        result=production_project.status(pid)|{"lyrics_status_resolved":bool(preserved.get("lyrics_status_resolved")),"genre_authority_resolved":bool(preserved.get("genre_authority_resolved"))}
    needs=[]
    if not result.get("lyrics_status_resolved"):needs.append("lyrics status")
    if not result.get("genre_authority_resolved"):needs.append("genre")
    suffix=f" · needs {', '.join(needs)}" if needs else ""
    tool_api._refresh_boot_capsule(pid)
    base.update_job(job["id"],status="complete",progress=100,result=f"Reference/music analysis complete{suffix}",finished_at=base.now())
def assemble_production_job(job):
    pid=job["project"];base.update_job(job["id"],status="running",started_at=base.now(),progress=10,result="Assembling accepted shot proofs…")
    result=production_assembly.assemble(pid,width=int(job.get("width") or 1280),height=int(job.get("height") or 720))
    asset=result.get("asset") or {}
    tool_api._refresh_boot_capsule(pid)
    label = "Noncommercial workprint ready in Media" if result.get("research_workprint") else "Assembly ready"
    base.update_job(job["id"],status="complete",progress=100,result=f"{label} · {asset.get('metadata',{}).get('duration_seconds','?')}s · {asset.get('id','')}",finished_at=base.now())
def execute_job(job):
    handlers={"ffmpeg_check":lambda:base.run_ffmpeg_check(job["id"]),"analyze_media":lambda:base.analyze_asset(job["id"],job["asset_id"]),"make_proxy":lambda:base.make_proxy(job["id"],job["asset_id"]),"extract_review_frames":lambda:base.extract_review_frames(job["id"],job["asset_id"]),"qc_media":lambda:base.qc_asset(job["id"],job["asset_id"]),"sync_project":lambda:sync_project_job(job),"analyze_production":lambda:analyze_production_job(job),"assemble_production":lambda:assemble_production_job(job),"render_local_shot":lambda:production_render.execute(job)}
    fn=handlers.get(job.get("type"))
    if job.get("type")=="import_runner_workprint":fn=lambda:production_render.import_workprint(job)
    if not fn:return base.update_job(job["id"],status="failed",progress=100,result=f"unknown job type: {job.get('type')}",finished_at=base.now())
    operations={"analyze_production":"production.analyze","assemble_production":"assembly.run",
                "render_local_shot":"render.local_shot","import_runner_workprint":"github.import_workprint"}
    try:
        operation=operations.get(job["type"])
        if operation:tool_api._require_runtime_gate(job["project"],operation)
        fn()
    except Exception as exc:base.update_job(job["id"],status="failed",progress=100,result=str(exc)[:600],finished_at=base.now())
def worker_loop(index):
    while True:
        job=JOB_QUEUE.get()
        try:execute_job(job)
        finally:JOB_QUEUE.task_done()
def dispatch_job(job):JOB_QUEUE.put(job)
def start_workers():
    for index in range(WORKER_COUNT):threading.Thread(target=worker_loop,args=(index,),name=f"godrender-worker-{index+1}",daemon=True).start()
def system_snapshot():
    usage=shutil.disk_usage(base.RUNTIME)
    with base.LOCK:
        running=sum(1 for j in base.STATE["jobs"] if j.get("status")=="running");queued=sum(1 for j in base.STATE["jobs"] if j.get("status")=="queued");stored=sum(int(a.get("size_bytes") or 0)+int(a.get("proxy_size_bytes") or 0) for a in base.STATE["assets"]);projects=len(base.STATE["projects"]);assets=len(base.STATE["assets"])
    return {"workers":WORKER_COUNT,"queue_depth":JOB_QUEUE.qsize(),"running_jobs":running,"queued_jobs":queued,"projects":projects,"assets":assets,"stored_bytes":stored,"disk":{"total":usage.total,"used":usage.used,"free":usage.free},"storage":storage.status(),"core":CORE.status(),"tool_count":len(all_tool_schemas()),"harness":harness_tools.status()}
def prepare_project(pid):
    """Idempotent across repeated browser clicks; do not queue duplicate expensive work."""
    created=[]
    with base.LOCK:
        assets=[dict(a) for a in base.STATE["assets"] if a.get("project")==pid and a.get("status")=="ready"]
        active={(j.get("type"),j.get("asset_id")) for j in base.STATE["jobs"]
                if j.get("project")==pid and j.get("status") in {"queued","running"}}
        for asset in assets:
            needed=[]
            m=asset.get("metadata") or {}
            if m.get("video_codec"):
                if not asset.get("proxy_url"):needed.append("make_proxy")
                if not asset.get("review_frames"):needed.append("extract_review_frames")
            if (asset.get("qc") or {}).get("status")!="pass":needed.append("qc_media")
            for typ in needed:
                key=(typ,asset["id"])
                if key not in active:
                    created.append(base.add_job(typ,pid,asset["id"]))
                    active.add(key)
    for job in created:dispatch_job(job)
    return created
def _tool_call(name: str, args: dict):
    if name.startswith("harness."):
        return harness_tools.call(name,args)
    return tool_api.call_tool(name,args,dispatch_job=dispatch_job,prepare_project=prepare_project)


def _remote_auth(handler):
    ok,reason=remote_bridge.authorize(handler.headers)
    rid=remote_bridge.request_id(handler.headers)
    return ok,reason,rid


def _json_body(handler):
    try:
        length=int(handler.headers.get("Content-Length","0") or 0)
    except ValueError:
        raise ValueError("invalid Content-Length")
    if length < 0 or length > 2*1024*1024:
        raise ValueError("JSON request must be between 0 and 2 MiB")
    raw=handler.rfile.read(length) if length else b"{}"
    try:
        data=json.loads(raw.decode("utf-8"));return data if isinstance(data,dict) else {}
    except Exception as exc:raise ValueError(f"invalid JSON: {exc}")

CHAT = PrivateChat(base.RUNTIME)


def _apply_chat_direction(project, direction):
    current = _tool_call("operating.status", {"project_id": project})
    if not current.get("configured") or not current.get("exact_next_action"):
        raise ValueError("Configure Director Brain for this project before applying a chat direction.")
    if current.get("current_user_direction") != direction:
        _tool_call("operating.update_next_action", {"project_id": project,
                   "current_user_direction": direction, "exact_next_action": current["exact_next_action"]})


class StackHandler(base.Handler):
    server_version="GodRenderStudio/1.0"

    def consultation(self, *, agent, query, submitting=False):
        if agent:
            project = CHAT.agent_project(self.headers.get("Authorization", ""))
            if not project:
                return self.send_json({"error": "Valid project consultation token required"}, 401)
        else:
            if not self.require_studio(mutating=submitting):
                return
        data = _json_body(self) if submitting else None
        if not agent:
            project = data.get("project") if data is not None else query.get("project", [None])[0]
        if not isinstance(project, str) or not base.find_project(project):
            return self.send_json({"error": "Studio project not found"}, 404)
        if data is None:
            result = CHAT.state(query.get("chat", [None])[0], scope=project)
            if query.get("evidence") == ["1"]:
                result["evidence"] = project_consult.evidence(project, shot_id=query.get("shot", [None])[0])
            return self.send_json({**result, "project": project, "drive_brain": brain_evidence.status(project)})
        if not agent and data.get("action") in {"grant", "revoke"}:
            return self.send_json(CHAT.access(project, data["action"] == "grant"))
        facts = (project_consult.evidence(project, data.get("body"), data.get("shot"))
                 if data.get("action") == "send" else "")
        return self.send_json(CHAT.submit(data, scope=project, actor="agent" if agent else "owner", facts=facts,
                                          apply_direction=None if agent else _apply_chat_direction), 202)

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        if path in {"/api/project-chat", "/api/project-consult"}:
            try:
                return self.consultation(agent=path.endswith("consult"), query=parse_qs(url.query, keep_blank_values=True))
            except ValueError as exc:
                return self.send_json({"error": str(exc)}, 400)
        if path == "/api/private-chat":
            if not self.require_studio(mutating=False):
                return
            params = parse_qs(url.query, keep_blank_values=True)
            return self.send_json(CHAT.state(params.get("chat", [None])[0]))
        if path=="/api/remote/health":
            if not remote_bridge.enabled():
                return self.send_json({"ok":False,"error":"remote bridge disabled"},404)
            return self.send_json({"ok":True,"schema":"godrender.remote-health.v1","bridge":"existing_stack_adapter"})
        if path=="/api/remote/capabilities":
            ok,reason,rid=_remote_auth(self)
            if not ok:return self.send_json({"ok":False,"error":reason,"request_id":rid},401)
            names=[x.get("name") for x in all_tool_schemas() if isinstance(x,dict) and x.get("name")]
            return self.send_json({"ok":True,"request_id":rid,"result":remote_bridge.capability_document(names,harness_enabled=harness_tools.status().get("enabled",False))})
        if path in {"/api/system","/api/storage","/api/core","/api/tools"}:
            if not self.require_studio(mutating=False):return
        if path=="/api/system":return self.send_json(system_snapshot())
        if path=="/api/storage":return self.send_json(storage.status())
        if path=="/api/core":return self.send_json(CORE.status())
        if path=="/api/tools":return self.send_json({"schema":"godrender.tools.v1","tools":all_tool_schemas()})
        return super().do_GET()
    def do_POST(self):
        path=urlparse(self.path).path
        if path in {"/api/project-chat", "/api/project-consult"}:
            try:
                return self.consultation(agent=path.endswith("consult"), query={}, submitting=True)
            except ValueError as exc:
                return self.send_json({"error": str(exc)}, 400)
            except RuntimeError as exc:
                return self.send_json({"error": str(exc)}, 409)
        if path == "/api/private-chat":
            if not self.require_studio(mutating=True):
                return
            try:
                result = CHAT.submit(_json_body(self))
            except ValueError as exc:
                return self.send_json({"error": str(exc)}, 400)
            return self.send_json(result, 202)
        if path=="/api/remote/call":
            ok,reason,rid=_remote_auth(self)
            if not ok:return self.send_json({"ok":False,"error":reason,"request_id":rid},401)
            try:
                data=_json_body(self);name=str(data.get("name") or "");args=data.get("arguments") if isinstance(data.get("arguments"),dict) else {}
                valid={x.get("name") for x in all_tool_schemas() if isinstance(x,dict)}
                if name not in valid:return self.send_json({"ok":False,"error":"unknown or unapproved tool","request_id":rid},400)
                result=_tool_call(name,args)
                return self.send_json({"ok":True,"request_id":rid,"tool":name,"result":result})
            except ValueError as exc:return self.send_json({"ok":False,"error":str(exc),"request_id":rid},400)
            except Exception as exc:return self.send_json({"ok":False,"error":str(exc),"request_id":rid},500)
        if path=="/api/auth/session":return super().do_POST()
        if not self.require_studio(mutating=True):return
        if path=="/api/core/bootstrap":
            try:
                data=_json_body(self);result=CORE.bootstrap(bool(data.get("offline",False)));return self.send_json(result,200 if result.get("bootstrapped") else 409)
            except Exception as exc:return self.send_json({"error":str(exc)},400)
        if path=="/api/tools/call":
            try:
                data=_json_body(self);name=str(data.get("name") or "");args=data.get("arguments") if isinstance(data.get("arguments"),dict) else {}
                if not name:return self.send_json({"error":"tool name is required"},400)
                result=_tool_call(name,args)
                return self.send_json({"ok":True,"tool":name,"result":result})
            except ValueError as exc:return self.send_json({"ok":False,"error":str(exc)},400)
            except Exception as exc:return self.send_json({"ok":False,"error":str(exc)},500)
        if path.startswith("/api/projects/") and path.endswith("/prepare"):
            parts=path.strip("/").split("/");pid=parts[2]
            if not base.find_project(pid):return self.send_json({"error":"project not found"},404)
            jobs=prepare_project(pid);return self.send_json({"jobs":jobs,"count":len(jobs)},202)
        if path.startswith("/api/projects/") and path.endswith("/sync"):
            parts=path.strip("/").split("/");pid=parts[2]
            if not base.find_project(pid):return self.send_json({"error":"project not found"},404)
            if not storage.status().get("configured"):return self.send_json({"error":"external storage is not configured","storage":storage.status()},409)
            job=base.add_job("sync_project",pid,None);dispatch_job(job);return self.send_json(job,202)
        return super().do_POST()

if __name__=="__main__":
    base.load_state();base.dispatch_job=dispatch_job;start_workers();host=os.environ.get("GODRENDER_HOST","127.0.0.1");base.studio_security.validate_bind(host);port=int(os.environ.get("GODRENDER_PORT","8080"));print(f"GodRender Studio: http://127.0.0.1:{port}");print(f"Bind: {host}:{port}");print(f"Workspace: {base.RUNTIME}");print(f"Workers: {WORKER_COUNT}");print(f"Storage: {storage.status()['detail']}");print(f"Canonical core: {'loaded' if CORE.status().get('bootstrapped') else 'not bootstrapped'}");print(f"Tool API: {len(all_tool_schemas())} tools")
    if os.environ.get("GODRENDER_CORE_AUTOBOOT","").strip().lower() in {"1","true","yes"}:threading.Thread(target=CORE.bootstrap,name="godrender-core-bootstrap",daemon=True).start()
    with ThreadingHTTPServer((host,port),StackHandler) as server:
        CHAT.start()
        brain_evidence.start()
        server.serve_forever()
