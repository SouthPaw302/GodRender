#!/usr/bin/env python3
"""Publish real GodRender render evidence to Drive with opt-in service credentials.

Always create a durable outbox when Drive cannot be reached. Never write approval.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_ID="1Xi2wSER-vEIjy52FTKA5RvMXNnGrTxoYiEoPhyXw77c"
TAB="EVIDENCE & GAPS"
BASE=f"https://sheets.googleapis.com/v4/spreadsheets/{DEFAULT_ID}/values/"

def proof_row(receipt, run_url):
    if receipt.get("schema")!="godrender.film-receipt.v1":
        raise ValueError("unrecognized film proof schema")
    if receipt.get("status")!="TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING" or receipt.get("production_complete") is not False or receipt.get("human_visual_approval") is not False:
        raise ValueError("receipt must be technical-only and explicitly unapproved")
    if (receipt.get("fixture") is not False or not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get("sha256")))
            or not isinstance(receipt.get("shards"),list) or not receipt["shards"]):
        raise ValueError("receipt missing real media evidence")
    run = re.fullmatch(r"https://github\.com/SouthPaw302/GodRender/actions/runs/([1-9]\d*)", run_url)
    if not run:
        raise ValueError("run URL not from GodRender Actions")
    return [
        "GR-RUN-"+run[1],
        "GodRender hash-pinned render and FX executed",
        "Film SHA-256 "+receipt["sha256"]+"; "+str(len(receipt["shards"]))+" verified moving shards",
        "TECHNICAL_RENDER_PASS_VISUAL_REVIEW_PENDING",
        "Human Director review and release permission still required; never auto-approve",
        "SouthPaw302/GodRender",
        run_url,
        "PROOF_STORED_NOT_CREATIVE_APPROVAL"
    ]


def assembly_row(assembly, project_key):
    digest = assembly.get("sha256")
    qc = assembly.get("qc", {})
    shots = assembly.get("shot_evidence")
    if (assembly.get("schema") != "godrender.assembly.v1" or not re.fullmatch(r"[a-f0-9]{64}", str(digest))
            or not isinstance(shots, list) or not shots
            or qc.get("decode_probe") != "PASS" or qc.get("duration_match") != "PASS"
            or qc.get("video_present") is not True or qc.get("audio_present") is not True):
        raise ValueError("verified Studio assembly evidence required")
    return [f"GR-ASSEMBLY-{project_key[:16]}-{digest}", "GodRender Studio assembly probe",
            f"Film SHA-256 {digest}; {len(shots)} reviewed shot inputs", "TECHNICAL_ASSEMBLY_PROBE_PASS_VISUAL_REVIEW_PENDING",
            "Assembly probe recorded. Full-film visual review and release are separate.",
            "SouthPaw302/GodRender", "Studio workstation", "PROOF_STORED_NOT_CREATIVE_APPROVAL"]

def _credentials(*, read_only=False):
    secret=os.environ.get("GODRENDER_DRIVE_SA_JSON","").strip()
    if not secret:
        return None
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request
    creds=service_account.Credentials.from_service_account_info(
        json.loads(secret),scopes=["https://www.googleapis.com/auth/spreadsheets" + (".readonly" if read_only else "")]
    )
    creds.refresh(Request())
    return creds.token

def _call(method,url,token,payload=None):
    headers={"Authorization":"Bearer "+token}
    if payload is not None:headers["Content-Type"]="application/json"
    body=json.dumps(payload).encode() if payload is not None else None
    request=urllib.request.Request(url,headers=headers,data=body,method=method)
    with urllib.request.urlopen(request,timeout=35) as result:
        return json.load(result)

def values(range_name, token):
    return _call("GET", BASE + urllib.parse.quote(range_name, safe="!:"), token).get("values", [])


def save_record(out, record):
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as stream:
        staged = Path(stream.name)
        stream.write((json.dumps(record, indent=2) + "\n").encode())
    try:
        staged.replace(out)
    finally:
        staged.unlink(missing_ok=True)


def queue_row(row, out):
    if out.exists():
        current = json.loads(out.read_text(encoding="utf-8"))
        if current.get("row") == row:
            return current
        if (current.get("schema") != "godrender.brain-proof.v1"
                or proof_row(current.get("film_receipt", {}), row[6]) != row):
            raise ValueError("Outbox already contains different render evidence")
    record = {"schema": "godrender.brain-writeout.v1", "target": DEFAULT_ID, "row": row,
              "status": "PENDING_VERIFIED_DRIVE_CREDENTIALS"}
    save_record(out, record)
    return record


def sync_record(out):
    record = json.loads(out.read_text(encoding="utf-8"))
    previous = dict(record)
    row = record["row"]
    if record.get("target") != DEFAULT_ID or os.environ.get("GODRENDER_DRIVE_SHEET", DEFAULT_ID) != DEFAULT_ID:
        raise ValueError("unauthorized Drive spreadsheet target")
    try:
        token = _credentials()
        if not token:
            record["status"] = "PENDING_VERIFIED_DRIVE_CREDENTIALS"
        else:
            range_name = f"'{TAB}'!A:H"
            existing = [item for item in values(range_name, token) if item and item[0] == row[0]]
            if existing == [row]:
                record["status"] = "PUBLISHED_VERIFIED_DRIVE"
            elif existing:
                record["status"] = "DRIVE_EVIDENCE_CONFLICT"
            else:
                endpoint = BASE + urllib.parse.quote(range_name, safe="!:")
                result = _call("POST", endpoint + ":append?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
                               token, {"values": [row]})
                updated = (result.get("updates") or {}).get("updatedRange")
                record["updated_range"] = updated
                record["status"] = ("PUBLISHED_VERIFIED_DRIVE" if updated and values(updated, token) == [row]
                                    else "PENDING_DRIVE_READBACK")
    except Exception:
        record["status"] = "PENDING_DRIVE_RETRY"
    if record != previous:
        save_record(out, record)
    return record


def publish(receipt_path,run_url,outbox_path=None):
    receipt = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    out = Path(outbox_path) if outbox_path else Path(receipt_path).parent / "BRAIN_OUTBOX.json"
    queue_row(proof_row(receipt, run_url), out)
    return sync_record(out)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--receipt",required=True)
    p.add_argument("--run-url",required=True)
    p.add_argument("--outbox")
    a=p.parse_args()
    print(json.dumps(publish(a.receipt,a.run_url,a.outbox),indent=2))

if __name__=="__main__":
    main()
