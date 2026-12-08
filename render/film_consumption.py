"""Film-level downstream specialist evidence. Call only after verified export."""
from __future__ import annotations
import re
from pathlib import Path
from general.reusable.tools.specialist_contract import AUDIO_RESULTS,sha
HEX=re.compile(r"^[0-9a-f]{64}$")
REQ=re.compile(r"^[0-9a-f]{32}$")
def _binding(row,role):
    pid=row.get("provider")
    if not pid:return None # Legacy cue is not specialist proof.
    if not REQ.fullmatch(str(row.get("request_id",""))) or not HEX.fullmatch(str(row.get("receipt_sha256",""))) or not HEX.fullmatch(str(row.get("source_sha256",""))):
        raise ValueError("film specialist lacks source/receipt identity")
    if type(row.get("run_id")) is not int or row["run_id"]<=0 or not row.get("model_revision"):raise ValueError("film specialist runner/model identity missing")
    return {"provider":pid,"request_id":row["request_id"],"run_id":row["run_id"],"model_revision":row["model_revision"],"receipt_sha256":row["receipt_sha256"],"source_sha256":row["source_sha256"],"role":role}

def reconcile(*,video,shots,stems=None,captions=None,audio_present=False,subtitle_present=False):
    rows=[];seen=set()
    for shot in shots:
        original=shot.get("approved_proof") or shot
        items=([original["source_specialist_consumption"]] if original.get("source_specialist_consumption") else [])+original.get("spatial_inputs",[])
        for item in items:
            if not item or not item.get("request_id"):continue
            key=(item["provider"],item["request_id"],"picture")
            if key not in seen:
                seen.add(key);rows.append({"provider":item["provider"],"request_id":item["request_id"],"role":"picture","run_id":item.get("run_id"),"model_revision":item.get("model_revision"),"source_sha256":item.get("input_sha256",item.get("source_sha256")),"output_sha256":item.get("output_sha256",item.get("outputs")),"shot_id":shot.get("shot"),"shot_sha256":shot.get("video_sha256")})
    if stems and not audio_present:raise ValueError("selected stems not exported")
    for row in stems or []:
        provider=row.get("provider")
        if provider and provider not in AUDIO_RESULTS:raise ValueError("unknown audio specialist")
        binding=_binding(row,"audio")
        if binding:rows.append(binding|{"start_ms":row["start_ms"],"gain_db":row["gain_db"]})
    if captions:
        if not subtitle_present:raise ValueError("selected subtitles not exported")
        binding=_binding(captions,"captions")
        if binding:
            if binding["provider"]!="whisper-cpu":raise ValueError("wrong subtitle provider")
            rows.append(binding|{"start_ms":captions["start_ms"]})
    return {"schema":"godrender.film-consumption.v1","film_sha256":sha(Path(video)),"shot_coverage":[(s.get("approved_proof") or s)["scene_coverage"] for s in shots if (s.get("approved_proof") or s).get("scene_coverage")],"legacy_shots":[s.get("shot") for s in shots if not (s.get("approved_proof") or s).get("scene_coverage")],"specialist_consumption":rows,"creative_approval":False}
