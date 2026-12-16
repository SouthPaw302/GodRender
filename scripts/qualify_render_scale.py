"""Hosted render scaling qualification; synthetic audio/still, tracked source clip."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import wave
import math
import array

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from render.godrender_runtime import (fixture, manifest_load, manifest_digest,
    render_one, assemble, verify_shard, sha256, current_godrender_commit)

COUNTS = (1, 2, 4, 8, 20)
def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True)+"\n")
def load(path):
    return json.loads(path.read_text())
def manifest(root):
    return manifest_load(root/"manifest.json", root)
def stage(root):
    root.mkdir(parents=True, exist_ok=True)
    p=root/"manifest.json"
    d=fixture(root,p)
    source=root/"source-proof.mp4"
    shutil.copyfile(ROOT/"general/reusable/fx_v2/proofs/FX2_PROOF02_LIVING_SCENE_CANONICAL.mp4",source)
    still=d["shots"][0]["image"]
    rows=[]
    frame=0
    for i in range(20):
        video=i%2==1
        seconds=2 if video else 10
        shot={"id":f"s{i+1:02d}","mode":"video_fx" if video else "still_fx",
              "seconds":seconds,"start_frame":frame,
              "fx_ids":["FX2-LIGHT-001" if video else "FX2-ATM-001"]}
        if video:
            shot.update(video={"path":source.name,"sha256":sha256(source)},preserve_video_timing=True)
        else:
            shot["image"]=still
        rows.append(shot)
        frame+=seconds*24
    rate=22050
    audio=root/"music.wav"
    # 120 s of bounded, synthetic PCM; no external assets.
    tone=array.array("h",(int(5000*math.sin(2*math.pi*220*i/rate)) for i in range(rate)))
    if sys.byteorder!="little":tone.byteswap()
    with wave.open(str(audio),"wb") as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate)
        for _ in range(frame//24):f.writeframesraw(tone.tobytes())
    d.update(shots=rows,audio={"path":audio.name,"sha256":sha256(audio)})
    save(p,d)
    manifest(root)
    print("STAGED",len(rows),frame,manifest_digest(d))

def worker(root,out,count,index):
    if count not in COUNTS or not 0<=index<count:raise ValueError("invalid worker partition")
    d=manifest(root)
    # Stride by two-shot pairs to balance still/video complexity across workers.
    # Deterministic contiguous pair allocation; 20-worker case uses one shot each.
    chosen=[s for i,s in enumerate(d["shots"]) if ((i//2 if count<=10 else i)%count)==index]
    if not chosen:raise ValueError("empty worker partition")
    out.mkdir(parents=True,exist_ok=True)
    start=time.time()
    records=[]
    for s in chosen:
        t=time.monotonic()
        rec=render_one(d,s,root,out/s["id"])
        records.append({"shot":s["id"],"seconds":time.monotonic()-t,"sha256":rec["video_sha256"]})
    save(out/"worker.json",{"count":count,"index":index,"start":start,"end":time.time(),
        "runner":os.environ.get("RUNNER_NAME"),"job":os.environ.get("GITHUB_JOB"),
        "commit":current_godrender_commit(),"manifest":manifest_digest(d),"shots":records})

def digest_stream(video,kind):
    codec=["-c:v","rawvideo","-threads","1"] if kind=="v" else ["-c:a","pcm_s16le"]
    return subprocess.check_output(["ffmpeg","-v","error","-i",str(video),"-map",f"0:{kind}:0",*codec,"-f","hash","-hash","sha256","-"],text=True).strip()

def validate_film(d,out,rec):
    video=out/"godrender_review.mp4"
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(video),"-f","null","-"],check=True)
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-show_format","-of","json",str(video)]))
    v=next(s for s in probe["streams"] if s["codec_type"]=="video")
    a=next(s for s in probe["streams"] if s["codec_type"]=="audio")
    frames=sum(round(s["seconds"]*d["fps"]) for s in d["shots"])
    assert len(rec["shards"])==20 and int(v["nb_read_frames"])==frames==2880
    assert abs(float(probe["format"]["duration"])-120)<0.15 and int(a["nb_read_frames"])>0
    assert all(s["nonidentical_frames"]>0 for s in rec["shards"])
    assert rec["fixture"] and not rec["production_complete"] and not rec["human_visual_approval"]
    return {"manifest":manifest_digest(d),"commit":rec["source_commit"],"video":digest_stream(video,"v"),
        "audio":digest_stream(video,"a"),"mp4":sha256(video),"frames":frames,"duration":120}

def collect(root,downloads,out,count):
    d=manifest(root)
    shards=out/"shards";shards.mkdir(parents=True,exist_ok=True)
    workers=[]
    for folder in sorted(downloads.iterdir()):
        row=load(folder/"worker.json")
        assert row["count"]==count and row["commit"]==current_godrender_commit() and row["manifest"]==manifest_digest(d)
        workers.append(row)
        for item in row["shots"]:
            sid=item["shot"]
            if (shards/sid).exists():raise ValueError("duplicate shard "+sid)
            shutil.copytree(folder/sid,shards/sid)
    assert sorted(w["index"] for w in workers)==list(range(count))
    assert len({w["runner"] for w in workers})==count and all(w["runner"] for w in workers)
    t=time.monotonic()
    final=out/"final"
    rec=assemble(d,root,shards,final)
    report=validate_film(d,final,rec)
    report.update(count=count,worker_window_seconds=max(w["end"] for w in workers)-min(w["start"] for w in workers),
        sum_worker_compute_seconds=sum(w["end"]-w["start"] for w in workers),
        assemble_and_qc_seconds=time.monotonic()-t,workers=workers)
    save(final/"scale_report.json",report)
    print(json.dumps({k:v for k,v in report.items() if k!="workers"},indent=2))

def recover(root,downloads,out,baseline):
    d=manifest(root)
    shards=out/"shards";shards.mkdir(parents=True,exist_ok=True)
    for folder in sorted(downloads.iterdir()):
        for item in load(folder/"worker.json")["shots"]:
            sid=item["shot"]
            shutil.copytree(folder/sid,shards/sid)
    missing="s04";bad="s09"
    shutil.rmtree(shards/missing)
    (shards/bad/(bad+".mp4")).write_bytes(b"deliberate corruption")
    def reject():
        try:assemble(d,root,shards,out/"rejected")
        except RuntimeError as exc:return str(exc)
        raise AssertionError("invalid assembly accepted")
    first=reject()
    assert "missing" in first
    # Restore directory only, ensuring corrupted shard is actually detected separately.
    (shards/missing).mkdir()
    shot=next(s for s in d["shots"] if s["id"]==missing)
    render_one(d,shot,root,shards/missing)
    second=reject()
    assert bad in second
    commit=current_godrender_commit()
    untouched={}
    rerendered=[missing]
    for s in d["shots"]:
        sid=s["id"]
        if sid==missing:continue
        v=shards/sid/(sid+".mp4")
        try:verify_shard(d,s,load(shards/sid/(sid+".receipt.json")),v,commit)
        except (RuntimeError,OSError,ValueError):
            shutil.rmtree(shards/sid)
            render_one(d,s,root,shards/sid)
            rerendered.append(sid)
        else:untouched[sid]=sha256(v)
    assert sorted(rerendered)==[missing,bad] and len(untouched)==18
    final=out/"final"
    rec=assemble(d,root,shards,final)
    report=validate_film(d,final,rec)
    expected=load(baseline)
    assert all(report[k]==expected[k] for k in ("manifest","commit","video","audio"))
    assert all(sha256(shards/sid/(sid+".mp4"))==h for sid,h in untouched.items())
    report.update(missing_rejected=first,corruption_rejected=second,rerendered=rerendered,preserved=18,qualified=True)
    save(final/"recovery_report.json",report)
    print(json.dumps(report,indent=2))

def compare(downloads,out):
    rows=[load(downloads/f"scale-film-{n}"/"scale_report.json") for n in COUNTS]
    base=rows[0]
    assert all(all(row[k]==base[k] for k in ("manifest","commit","video","audio","frames")) for row in rows)
    summary=[]
    for row in rows:
        summary.append({k:row[k] for k in ("count","worker_window_seconds","sum_worker_compute_seconds","assemble_and_qc_seconds","mp4")}|{"compute_window_speedup":base["worker_window_seconds"]/row["worker_window_seconds"]})
    report={"qualified":True,"arms":summary,"decoded_media_identical":True,
            "mp4_identical":all(row["mp4"]==base["mp4"] for row in rows),
            "scope":"Worker render window excludes setup before first worker render; job timing and provisioning are separately visible in Actions. Arms run serially."}
    save(out,report)
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["stage","worker","collect","recover","compare"])
    p.add_argument("--root",type=Path);p.add_argument("--out",type=Path)
    p.add_argument("--downloads",type=Path);p.add_argument("--baseline",type=Path)
    p.add_argument("--count",type=int);p.add_argument("--index",type=int)
    a=p.parse_args()
    if a.mode=="stage":stage(a.root)
    elif a.mode=="worker":worker(a.root,a.out,a.count,a.index)
    elif a.mode=="collect":collect(a.root,a.downloads,a.out,a.count)
    elif a.mode=="recover":recover(a.root,a.downloads,a.out,a.baseline)
    else:compare(a.downloads,a.out)
