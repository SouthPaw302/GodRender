"""Durable Studio outbox for the shared Drive Brain evidence publisher."""
import hashlib
import json
import logging
import threading

import server as base
from render import brain_sync

_wake = threading.Event()
_lock = threading.Lock()
_terminal = {"PUBLISHED_VERIFIED_DRIVE", "DRIVE_EVIDENCE_CONFLICT"}


def _key(project):
    return hashlib.sha256(project.encode()).hexdigest()


def _root():
    return base.RUNTIME / "drive-brain-outbox"


def _queue(project, row):
    try:
        with _lock:
            record = brain_sync.queue_row(row, _root() / _key(project) / f"{row[0]}.json")
        _wake.set()
        return record["status"]
    except (OSError, ValueError):
        logging.getLogger(__name__).warning("Could not save the Studio Brain evidence outbox")
        return "BRAIN_OUTBOX_WRITE_FAILED"


def assembly(project, receipt):
    return _queue(project, brain_sync.assembly_row(receipt, _key(project)))


def runner(project, receipt, run_id):
    url = f"https://github.com/SouthPaw302/GodRender/actions/runs/{run_id}"
    return _queue(project, brain_sync.proof_row(receipt, url))


def status(project):
    results = []
    for path in sorted((_root() / _key(project)).glob("GR-*.json"), key=lambda path: path.stat().st_mtime,
                       reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            results.append({"id": record["row"][0], "status": record["status"]})
        except (OSError, ValueError, KeyError):
            continue
    return results


def _work():
    while True:
        _wake.clear()
        if not _root().exists():
            _wake.wait(60)
            continue
        for path in _root().glob("*/GR-*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if record["status"] not in _terminal:
                    brain_sync.sync_record(path)
            except (OSError, ValueError, KeyError):
                logging.getLogger(__name__).warning("Studio Brain evidence is still pending")
        _wake.wait(60)


def start():
    threading.Thread(target=_work, name="drive-brain-evidence", daemon=True).start()
