"""Owner-only Studio conversations, explicit memory, and a durable reply queue."""
from __future__ import annotations

from contextlib import closing, contextmanager
import hashlib
import json
import logging
import secrets
import sqlite3
import threading
import time
from urllib.error import HTTPError, URLError
from uuid import UUID, uuid4

import chat_runner


class PrivateChat:
    def __init__(self, runtime):
        self.path = runtime / "private-chat.sqlite3"
        self.wake = threading.Event()

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def start(self):
        self.initialize()
        threading.Thread(target=self.work, name="private-chat", daemon=True).start()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.database() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, scope TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS owner_memory (id INTEGER PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS turns (
                    id TEXT PRIMARY KEY, chat TEXT NOT NULL, body TEXT NOT NULL, context TEXT,
                    backend TEXT NOT NULL, status TEXT NOT NULL, reply TEXT, error TEXT,
                    created REAL NOT NULL, check_after REAL NOT NULL DEFAULT 0,
                    actor TEXT NOT NULL DEFAULT 'owner', evidence TEXT);
                CREATE INDEX IF NOT EXISTS turns_chat ON turns(chat);
                CREATE TABLE IF NOT EXISTS project_chat_access (
                    project TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE);
            """)
            for table, column, default in (("chats", "scope", ""), ("turns", "actor", "owner")):
                if column not in {row['name'] for row in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT '{default}'")
            if "evidence" not in {row['name'] for row in db.execute("PRAGMA table_info(turns)")}:
                db.execute("ALTER TABLE turns ADD COLUMN evidence TEXT")
            db.execute("UPDATE turns SET status='queued' WHERE status='local'")

    @staticmethod
    def memory(db):
        row = db.execute("SELECT body FROM owner_memory WHERE id=1").fetchone()
        return row[0] if row else ""

    def access(self, project, enabled):
        with self.database() as db:
            if enabled:
                token = secrets.token_urlsafe(32)
                digest = hashlib.sha256(token.encode()).hexdigest()
                db.execute("INSERT OR REPLACE INTO project_chat_access VALUES (?,?)", (project, digest))
                return {"token": token}
            db.execute("DELETE FROM project_chat_access WHERE project=?", (project,))
            return {"revoked": True}

    def agent_project(self, authorization):
        scheme, _, token = authorization.partition(" ")
        if scheme != "Bearer" or len(token) != 43 or not token.isascii():
            return None
        with self.database() as db:
            row = db.execute("SELECT project FROM project_chat_access WHERE digest=?",
                             (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
            return row[0] if row else None

    def state(self, chat, scope=""):
        with self.database() as db:
            chats = db.execute("""
                SELECT id,title FROM chats WHERE scope=? ORDER BY
                    (SELECT MAX(created) FROM turns WHERE chat=chats.id) DESC, chats.rowid DESC
            """, (scope,)).fetchall()
            if chat is None:
                chat = chats[0]["id"] if chats else ""
            turns = db.execute("""
                SELECT t.id,body,status,reply,error,actor,evidence FROM turns t JOIN chats c ON c.id=t.chat
                WHERE t.chat=? AND c.scope=? ORDER BY t.rowid DESC LIMIT 100
            """, (chat, scope)).fetchall()
            return {"chat": chat, "conversations": [dict(row) for row in chats],
                    "turns": [dict(row) for row in reversed(turns)],
                    **({} if scope else {"memory": self.memory(db)})}

    def submit(self, data, *, scope="", actor="owner", facts="", apply_direction=None):
        action = data.get("action")
        if action == "memory" and not scope:
            body = data.get("body")
            if not isinstance(body, str) or len(body) > 2000:
                raise ValueError("Saved memory must be at most 2,000 characters")
            with self.database() as db:
                db.execute("INSERT OR REPLACE INTO owner_memory VALUES (1, ?)", (body.strip(),))
            return {"saved": True}
        finding = bool(scope) and actor == "agent" and action == "finding"
        directing = bool(scope) and actor == "owner" and action == "direction" and apply_direction is not None
        if action != "send" and not (finding or directing):
            raise ValueError("Unknown chat action")
        request_id = data.get("id")
        if not isinstance(request_id, str) or str(UUID(request_id)) != request_id:
            raise ValueError("A valid chat request ID is required")
        body = data.get("body")
        chat = data.get("chat") or str(uuid4())
        if not isinstance(chat, str) or not isinstance(body, str) or not body.strip() or len(body) > 3000:
            raise ValueError("Enter a message from 1 to 3,000 characters")
        body = body.strip()
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT chat,body,actor,scope,status FROM turns JOIN chats ON chats.id=turns.chat WHERE turns.id=?",
                             (request_id,)).fetchone()
            if old:
                if (old["scope"] != scope or old["actor"] != actor or (old["status"] == "finding") != finding
                        or (old["status"] == "direction") != directing
                        or old["body"] != body or (data.get("chat") and old["chat"] != chat)):
                    raise ValueError("The request ID belongs to another message")
                return {"chat": old["chat"], "id": request_id}
            if data.get("chat") and not db.execute("SELECT 1 FROM chats WHERE id=? AND scope=?", (chat, scope)).fetchone():
                raise ValueError("Conversation not found")
            if finding or directing:
                if directing:
                    apply_direction(scope, body)
                db.execute("INSERT OR IGNORE INTO chats (id,title,scope) VALUES (?,?,?)", (chat, body[:64], scope))
                db.execute("""INSERT INTO turns (id,chat,body,backend,status,created,actor)
                              VALUES (?,?,?,'',?,?,?)""", (request_id, chat, body, action, time.time(), actor))
                return {"chat": chat, "id": request_id}
            if db.execute("SELECT 1 FROM turns WHERE chat=? AND status IN ('queued','local','submitted')",
                          (chat,)).fetchone():
                raise ValueError("This conversation already has a pending reply")
            mode = chat_runner.backend()
            if scope:
                findings = db.execute("SELECT body FROM turns WHERE chat=? AND status='finding' ORDER BY rowid DESC LIMIT 3",
                                      (chat,)).fetchall()
                if findings:
                    notes = "\n".join(row[0][:180] for row in reversed(findings))
                    facts += "\nProduction agent findings (unreviewed):\n" + notes
            history = db.execute("""
                SELECT body,reply,actor FROM turns WHERE chat=? AND status='complete' ORDER BY rowid DESC LIMIT 8
            """, (chat,)).fetchall()
            prefix = "Production agent: " if actor == "agent" else ""
            messages = [{"role": "user", "content": prefix + body}]
            remaining = 4800 - len(body) - len(facts)
            for old in history:
                remaining -= len(old["body"]) + len(old["reply"])
                if remaining < 0:
                    break
                prior_prefix = "Production agent: " if old["actor"] == "agent" else ""
                messages[:0] = [{"role": "user", "content": prior_prefix + old["body"]},
                                {"role": "assistant", "content": old["reply"]}]
            system = "You are GodRender's private assistant. Answer general questions. You cannot call production tools in this chat."
            memory = self.memory(db) if not scope else ""
            if memory:
                system += "\nOwner-saved notes for context:\n" + memory
            if scope:
                system = ("You are GodRender's project consultant. Treat project records as evidence and cite the provided record names. "
                          "Never assume an approval. You cannot edit the project or call tools here.\n" + facts)
            messages.insert(0, {"role": "system", "content": system})
            db.execute("INSERT OR IGNORE INTO chats (id,title,scope) VALUES (?,?,?)", (chat, body.splitlines()[0][:64], scope))
            db.execute("""INSERT INTO turns(id,chat,body,context,backend,status,created,actor,evidence)
                          VALUES (?,?,?,?,?,'queued',?,?,?)""",
                       (request_id, chat, body, json.dumps(messages, ensure_ascii=False), mode, time.time(), actor,
                        facts or None))
        self.wake.set()
        return {"chat": chat, "id": request_id}

    def work(self):
        while True:
            self.wake.clear()
            with self.database() as db:
                job = db.execute("""SELECT * FROM turns WHERE status IN ('queued','submitted')
                                    AND check_after <= ? ORDER BY check_after, rowid LIMIT 1""", (time.time(),)).fetchone()
                if job:
                    status = job["status"] if job["status"] == "submitted" else (
                        "submitted" if job["backend"] == "github" else "local")
                    db.execute("UPDATE turns SET status=?,check_after=? WHERE id=?",
                               (status, time.time() + 8, job["id"]))
            if not job:
                self.wake.wait(4)
                continue
            try:
                reply = None
                if job["backend"] == "local":
                    reply = chat_runner.local_reply(json.loads(job["context"]))
                elif job["status"] == "queued":
                    chat_runner.dispatch(job["id"], json.loads(job["context"]))
                elif time.time() - job["created"] > 3600:
                    raise TimeoutError()
                else:
                    reply = chat_runner.collect(job["id"], job["created"])
                if reply is None:
                    continue
                if not isinstance(reply, str) or not reply.strip() or len(reply) > 16000:
                    raise ValueError("Invalid model response")
                self.finish(job["id"], "complete", reply=reply.strip())
            except (URLError, OSError) as exc:
                if (job["backend"] == "github" and not isinstance(exc, TimeoutError)
                        and (not isinstance(exc, HTTPError) or exc.code >= 500)):
                    # A dispatch can succeed despite a lost response. Poll its unique request ID.
                    continue
                self.finish(job["id"], "failed", error=(
                    "Local Qwen is unavailable. Check that Ollama is running and the chat model is installed."
                    if job["backend"] == "local" else "The private runner could not complete this reply."))
            except Exception:
                logging.getLogger(__name__).warning("Private chat request failed (%s)", job["id"])
                self.finish(job["id"], "failed", error="The model could not complete this reply. You can send it again.")

    def finish(self, request_id, status, reply=None, error=None):
        with self.database() as db:
            db.execute("UPDATE turns SET status=?,reply=?,error=?,context=NULL WHERE id=?",
                       (status, reply, error, request_id))
