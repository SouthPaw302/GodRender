"""Private Qwen chat transport. Only encrypted packets cross GitHub Actions."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

WORKFLOW = "godrender-private-chat.yml"
MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"


def _validate_crypto():
    key = os.environ.get("GODRENDER_CHAT_KEY", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        raise ValueError("A 32-byte private chat key is required")
    if not shutil.which("node"):
        raise ValueError("Node.js is required for encrypted runner chat")


def _packet(operation, value, request_id, kind):
    result = subprocess.run(
        ["node", str(Path(__file__).with_name("chat_crypto.cjs"))],
        input=json.dumps({"operation": operation, "value": value, "id": request_id, "kind": kind}),
        encoding="utf-8", capture_output=True, timeout=10, check=False,
    )
    if result.returncode:
        raise ValueError("Private chat encryption or authentication failed")
    return json.loads(result.stdout)


def seal(value, request_id, kind):
    return _packet("seal", value, request_id, kind)


def unseal(packet, request_id, kind):
    return _packet("open", packet, request_id, kind)


def backend():
    mode = os.environ.get("GODRENDER_CHAT_BACKEND", "local")
    if mode == "local":
        return mode
    if mode != "github":
        raise ValueError("Unknown private chat backend")
    import github_actions as actions

    _validate_crypto()
    if not actions._token():
        raise ValueError("A GodRender Actions token is required")
    return mode


def local_reply(messages):
    model = os.environ.get("GODRENDER_CHAT_MODEL", "qwen2.5:0.5b")
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps({"model": model, "messages": messages, "stream": False,
                         "options": {"num_predict": 512, "num_ctx": 8192}}).encode(),
        headers={"Content-Type": "application/json"},
    )
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with transport.open(request, timeout=180) as response:
        return json.loads(response.read(512 * 1024))["message"]["content"]


def dispatch(request_id, messages):
    import github_actions as actions

    actions._request("POST", f"{actions.ROOT}/actions/workflows/{WORKFLOW}/dispatches", {
        "ref": "main", "inputs": {"request_id": request_id, "packet": seal(messages, request_id, "request")},
    }, token=actions._token())


def collect(request_id, created):
    import github_actions as actions
    from urllib.parse import urlencode

    params = urlencode({"branch": "main", "event": "workflow_dispatch", "per_page": 100,
                        "created": time.strftime(">=%Y-%m-%dT%H:%M:%SZ", time.gmtime(created - 60))})
    url = f"{actions.ROOT}/actions/workflows/{WORKFLOW}/runs?{params}"
    runs = actions._request("GET", url, token=actions._token()).get("workflow_runs", [])
    matches = [run for run in runs if run.get("display_title") == f"GodRender private chat {request_id}"
               and (run.get("head_repository") or {}).get("full_name") == actions.REPO
               and run.get("head_branch") == "main" and run.get("event") == "workflow_dispatch"]
    if len(matches) > 1:
        raise ValueError("Duplicate private chat runs")
    if not matches or matches[0].get("status") != "completed":
        return None
    run = matches[0]
    if run.get("conclusion") != "success":
        raise ValueError("Private chat runner failed")
    with tempfile.TemporaryDirectory() as path:
        directory = Path(path)
        actions.download_artifact(run["id"], f"godrender-chat-{request_id}", directory,
                                  {"reply.enc": 128 * 1024}, 256 * 1024)
        return unseal((directory / "reply.enc").read_text(encoding="ascii"), request_id, "reply")
