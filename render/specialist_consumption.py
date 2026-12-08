"""Reconcile actual specialist source bytes and reviewed runner evidence."""
from __future__ import annotations
import hashlib,json,os,shutil,tempfile
from pathlib import Path
from general.reusable.tools import specialist_contract as c
from general.reusable.tools.scene_coverage import digest

def source_binding(shot):
    return (shot.get("godot_inputs",{}).get("source") if shot.get("mode")=="godot" else shot.get("image") or shot.get("video"))

def verify_source(shot,input_root):
    evidence=shot.get("source_specialist")
    if evidence is None:return None
    if not isinstance(evidence,dict):raise ValueError("invalid specialist source binding")
    job=evidence["request"];rec=evidence["receipt"];provider=job["provider"]
    if provider not in {*c.GENERATION_PROVIDERS,*c.DERIVATIVE_OUTPUTS}:raise ValueError("provider does not produce reusable source media")
    output=c.result_files(provider)
    if len(output)!=1:raise ValueError("source specialist must have one registered output")
    name=next(iter(output));binding=source_binding(shot)
    if not binding:raise ValueError("specialist source requires actual shot input")
    root=Path(input_root).resolve();path=(root/binding["path"]).resolve()
    if root not in path.parents or not path.is_file() or c.sha(path)!=binding["sha256"]:raise ValueError("specialist input bytes changed")
    if rec.get("outputs",{}).get(name)!=binding["sha256"] or evidence.get("asset_sha256")!=binding["sha256"]:raise ValueError("specialist output does not match consumed source")
    if evidence.get("receipt_document_sha256")!=digest(rec) or evidence.get("creative_status")!="accepted":raise ValueError("specialist receipt or review missing")
    if job.get("run_id")!=rec.get("run_id"):raise ValueError("runner identity mismatch")
    if job.get("provider") in c.RESTRICTED_PROVIDERS and evidence.get("usage")!="noncommercial_evaluation":raise ValueError("restricted source usage must propagate")
    with tempfile.TemporaryDirectory() as tmp:
        dst=Path(tmp)/name
        try:os.link(path,dst)
        except OSError:shutil.copyfile(path,dst)
        c.verify_receipt(rec,job,Path(tmp))
    return {"provider":provider,"request_id":job["request_id"],"run_id":job["run_id"],"model_revision":rec["model_revision"],"input_sha256":rec["source_sha256"],"output_sha256":binding["sha256"],"receipt_document_sha256":digest(rec),"usage":evidence.get("usage")}

def expected_source(shot):
    e=shot.get("source_specialist")
    if not e:return None
    return {"provider":e["request"]["provider"],"request_id":e["request"]["request_id"],"run_id":e["request"]["run_id"],"model_revision":e["receipt"]["model_revision"],"input_sha256":e["receipt"]["source_sha256"],"output_sha256":e["asset_sha256"],"receipt_document_sha256":digest(e["receipt"]),"usage":e.get("usage")}
