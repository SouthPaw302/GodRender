"""Restrained GitHub Actions integration for native GodRender branches."""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlencode
import urllib.error
import urllib.request
import zipfile

REPO="SouthPaw302/GodRender"
WORKFLOW="godrender-production-render.yml"
ROOT="https://api.github.com/repos/"+REPO

def _token():
    return os.environ.get("GODRENDER_GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

def _request(method,url,payload=None,token=None):
    headers={"Accept":"application/vnd.github+json","User-Agent":"GodRender-Studio"}
    if token:headers["Authorization"]="Bearer "+token
    if payload is not None:headers["Content-Type"]="application/json"
    req=urllib.request.Request(url,headers=headers,
                data=json.dumps(payload).encode() if payload is not None else None,method=method)
    with urllib.request.urlopen(req,timeout=25) as response:
        data=response.read()
        return json.loads(data) if data else {}

def runs(branch=None):
    params={"per_page":15}
    if branch:
        params["branch"]=branch
    data=_request("GET",ROOT+"/actions/workflows/"+WORKFLOW+"/runs?"+urlencode(params),token=_token())
    return {"repo":REPO,"workflow":WORKFLOW,
            "runs":[{"id":r.get("id"),"status":r.get("status"),
                     "conclusion":r.get("conclusion"),"head_sha":r.get("head_sha"),
                     "branch":r.get("head_branch"),"event":r.get("event"),
                     "url":r.get("html_url")} for r in data.get("workflow_runs",[])]}


class ArtifactRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected=super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            redirected.remove_header("Authorization")
        return redirected


def download_workprint(branch, run_id, directory):
    """Fetch only the production workflow's technical artifact for the selected song."""
    if type(run_id) is not int or run_id < 1:
        raise ValueError("positive GitHub run ID required")
    token=_token()
    path=ROOT+"/actions/runs/"+str(run_id)
    run=_request("GET",path,token=token)
    if (run.get("head_branch")!=branch or run.get("event")!="workflow_dispatch"
            or run.get("conclusion")!="success" or (run.get("head_repository") or {}).get("full_name")!=REPO
            or str(run.get("path","")).split("@",1)[0]!=".github/workflows/"+WORKFLOW):
        raise ValueError("run must be a successful production dispatch from this GodRender song branch")
    limit=2*1024**3
    download_artifact(run_id, f"godrender-review-film-{run_id}", directory,
                      {"godrender_review.mp4":limit,"render_receipt.json":1024**2}, limit)
    return run


def download_artifact(run_id, expected_name, directory, members, limit):
    token=_token()
    path=ROOT+"/actions/runs/"+str(run_id)
    artifacts=_request("GET",path+"/artifacts",token=token).get("artifacts",[])
    item=next((a for a in artifacts if a.get("name")==expected_name and not a.get("expired")),None)
    if not item or type(item.get("id")) is not int or not 0 < item.get("size_in_bytes",0) <= limit:
        raise ValueError("artifact is missing, expired, or exceeds the workstation import limit")
    req=urllib.request.Request(ROOT+f'/actions/artifacts/{item["id"]}/zip',
                               headers={"User-Agent":"GodRender-Studio"})
    if token:
        req.add_unredirected_header("Authorization","Bearer "+token)
    download=directory/"artifact.zip"
    with urllib.request.build_opener(ArtifactRedirect()).open(req,timeout=60) as response, download.open("wb") as out:
        remaining=limit
        while chunk:=response.read(1024**2):
            remaining-=len(chunk)
            if remaining < 0:
                raise ValueError("artifact exceeds the workstation import limit")
            out.write(chunk)
    with zipfile.ZipFile(download) as contents:
        for name, maximum in members.items():
            matches=[entry for entry in contents.infolist() if entry.filename==name and 0 < entry.file_size <= maximum]
            if len(matches)!=1:
                raise ValueError(f"artifact must contain exactly one valid {name}")
            with contents.open(matches[0]) as source, (directory/name).open("wb") as target:
                shutil.copyfileobj(source,target)

def dispatch(*,project_id,ref,manifest,fixture,approval,native_status):
    if approval is not True:
        raise PermissionError("user must explicitly approve a GitHub Actions render")
    if not project_id:
        raise ValueError("project_id required")
    if not re.fullmatch(r"song/[a-z0-9][a-z0-9-]{0,63}",str(ref)):
        raise ValueError("only native GodRender song branches may launch a production render")
    if not native_status.get("remote_published") or native_status.get("branch")!=ref:
        raise RuntimeError("native GodRender branch must be pushed before dispatch")
    if fixture is not True:
        project_root="projects/"+str(ref).removeprefix("song/")+"/"
        if (not manifest.startswith(project_root)
                or not re.fullmatch(r"projects/[A-Za-z0-9_./-]+\.json",manifest)
                or ".." in manifest.split("/")):
            raise ValueError("manifest must be under the selected song's project directory")
        root=Path(native_status["path"])
        head=native_status.get("head") or ""
        if not re.fullmatch(r"[0-9a-f]{40}",head):
            raise ValueError("published branch has no verified commit")
        tracked=subprocess.run(["git","-C",str(root),"cat-file","-t",f"{head}:{manifest}"],
                               capture_output=True,text=True,timeout=10,check=False)
        if tracked.returncode or tracked.stdout.strip()!="blob":
            raise ValueError("manifest is missing from the published branch commit")
    token=_token()
    if not token:
        raise RuntimeError("GODRENDER_GITHUB_TOKEN / GH_TOKEN required to dispatch Actions")
    payload={"ref":ref,"inputs":{"fixture":"true" if fixture is True else "false",
                                   "manifest":"" if fixture is True else manifest}}
    if fixture is not True:
        payload["inputs"]["expected_commit"]=head
    _request("POST",ROOT+"/actions/workflows/"+WORKFLOW+"/dispatches",payload,token)
    return {"schema":"godrender.actions-dispatch.v1","repo":REPO,"workflow":WORKFLOW,
            "branch":ref,"status":"REQUEST_ACCEPTED_NOT_RENDER_COMPLETE",
            "requires_run_status_lookup":True,"human_release_approval":False}
