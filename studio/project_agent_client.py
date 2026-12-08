"""Project-scoped GodRender consultation client for a production agent."""
from __future__ import annotations

import argparse
import json
import os
import time
from urllib.parse import urlencode, urlsplit
import urllib.request
from uuid import uuid4

from studio_security import is_loopback


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ProjectAgentClient:
    def __init__(self, base_url, token):
        url = urlsplit(base_url)
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or url.path not in {"", "/"}
                or (url.scheme != "https" and not (url.scheme == "http" and is_loopback(url.hostname)))):
            raise ValueError("Studio URL must use HTTPS or HTTP on the local workstation")
        if not token:
            raise ValueError("Set GODRENDER_PROJECT_CHAT_TOKEN to the project's consultation token")
        self.url = base_url.rstrip("/") + "/api/project-consult"
        self.token = token
        self.transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def request(self, data=None, **query):
        target = self.url + ("?" + urlencode(query) if query else "")
        request = urllib.request.Request(target, data=json.dumps(data).encode() if data is not None else None,
                                         headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"})
        with self.transport.open(request, timeout=30) as response:
            return json.load(response)

    def state(self, chat=None, shot=None, evidence=False):
        query = {"chat": chat} if chat is not None else {}
        if evidence:
            query["evidence"] = "1"
        if shot:
            query["shot"] = shot
        return self.request(**query)

    def submit(self, body, *, chat=None, shot=None, finding=False):
        if chat is None:
            chat = self.state()["chat"]
        payload = {"action": "finding" if finding else "send", "id": str(uuid4()), "body": body, "chat": chat}
        if shot:
            payload["shot"] = shot
        return self.request(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--chat", help="Conversation ID (default is latest project chat)")
    parser.add_argument("--shot", help="Include the selected script entry")
    parser.add_argument("action", choices=["context", "ask", "finding"])
    parser.add_argument("message", nargs="?")
    args = parser.parse_args()
    try:
        client = ProjectAgentClient(args.url, os.environ.get("GODRENDER_PROJECT_CHAT_TOKEN"))
        if args.action == "context":
            print(json.dumps(client.state(args.chat, args.shot, evidence=True), ensure_ascii=False))
            return
        if not args.message:
            parser.error("A message is required")
        job = client.submit(args.message, chat=args.chat, shot=args.shot, finding=args.action == "finding")
        if args.action == "finding":
            print(json.dumps(job))
            return
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            for turn in client.state(job["chat"])["turns"]:
                if turn["id"] == job["id"] and turn["status"] in {"complete", "failed"}:
                    print(json.dumps({**job, **turn}, ensure_ascii=False))
                    return
            time.sleep(3)
        print(json.dumps({**job, "status": "pending"}))
    except ValueError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
