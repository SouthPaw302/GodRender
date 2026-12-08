import hashlib,json,os,sys
from pathlib import Path
from general.reusable.tools import specialist_contract as c
from general.reusable.tools import mesh_worker
from scripts.run_audio_specialist import audio_metadata
plan=json.loads(Path("projects/american-empire-scene02-new-edit/AUDIO_CUES.json").read_text())
root=Path(sys.argv[1]); out=Path(sys.argv[2]);out.mkdir(exist_ok=False)
items=[]
for task in plan["tasks"]:
    cue=task["id"]; d=root/("ae-s2-audio-"+cue);receipt=json.loads((d/"receipt.json").read_text());spec=json.loads(Path(task["manifest"]).read_text())
    request=hashlib.sha256((os.environ["GITHUB_SHA"]+"\n"+cue+"\n"+spec["source"]["sha256"]).encode()).hexdigest()[:32]
    expected={"project_id":"american-empire-scene02-new-edit","provider":task["provider"],"request_id":request,"source_commit":os.environ["GITHUB_SHA"],"source_sha256":spec["source"]["sha256"],"run_id":int(os.environ["GITHUB_RUN_ID"]),"run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"])}
    expected.update({k:spec[k] for k in c.AUDIO_FIELDS[task["provider"]]})
    c.verify_receipt(receipt,expected,d)
    cap=json.loads((d/"capability.json").read_text())
    mesh_worker.verify(cap,run_id=expected["run_id"],attempt=expected["run_attempt"],commit=expected["source_commit"],request=request)
    assert c.sha(d/"capability.json")==receipt["worker_capability_sha256"]
    media=audio_metadata(d/"stem.wav")
    assert media["sample_rate"]==receipt["media"]["sample_rate"]
    items.append({"id":cue,"provider":task["provider"],"sha256":c.sha(d/"stem.wav"),"duration":media["duration_seconds"],"rms":media["rms"],"peak":media["peak"],"request_id":request,"usage":receipt.get("usage"),"creative_status":"needs_review","requires_timing_adjustment":task["kind"]=="dialogue" and media["duration_seconds"]>task["end"]-task["start"]})
(out/"audio_receipt.json").write_text(json.dumps({"schema":"godrender.scene02.audio-collection.v1","status":"technical_candidates_pass_creative_review_pending","run_id":int(os.environ["GITHUB_RUN_ID"]),"source_commit":os.environ["GITHUB_SHA"],"picture_sha256":plan["picture_sha256"],"score_sha256":plan["score_sha256"],"count":len(items),"items":items,"private_score_included":False,"human_approval":False},indent=2))
