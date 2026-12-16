"""Chinese trip-hop director workprint: original audio, verified FLUX candidates, native fan-out."""
import argparse, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from render.godrender_runtime import manifest_load,manifest_digest,sha256,render_one,assemble
from general.reusable.tools.specialist_contract import JOB_SCHEMA,GENERATION_FIELDS,verify_receipt,require_opt_in
from general.reusable.tools.music_beat_worker import analyze_dsp

P=ROOT/"projects/chinese-trip-hop"
D=json.loads((P/"DIRECTOR_PLAN.json").read_text())
def save(p,d):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n")
def get_audio(out):
    # Private Drive transport only; no public sharing or unauthenticated fallback.
    import google.auth.transport.requests
    from google.oauth2 import service_account
    import requests
    raw=os.environ.get("GODRENDER_DRIVE_SA_JSON","").strip()
    if not raw:raise RuntimeError("Private source requires configured GODRENDER_DRIVE_SA_JSON with read access to this file")
    cred=service_account.Credentials.from_service_account_info(json.loads(raw),scopes=["https://www.googleapis.com/auth/drive.readonly"])
    cred.refresh(google.auth.transport.requests.Request())
    r=requests.get("https://www.googleapis.com/drive/v3/files/"+D["drive_file_id"],params={"alt":"media"},headers={"Authorization":"Bearer "+cred.token},timeout=90)
    if r.status_code!=200:raise RuntimeError("Private Drive audio read failed: HTTP "+str(r.status_code)+"; grant the configured service account read access")
    out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(r.content)
    if sha256(out)!=D["source_sha256"]:raise RuntimeError("Source audio checksum mismatch")
def request(id):
    row=next(v for v in D["visuals"] if v["id"]==id)
    require_opt_in(json.loads((P/"OPERATING_ORDER.json").read_text()),"flux-cpu")
    path=P/"prompts"/(id+".txt")
    if path.read_text().strip()!=row["prompt"]:raise ValueError("prompt changed")
    man=P/"requests"/(id+".json")
    spec={"schema":JOB_SCHEMA,"project_id":D["project_id"],"provider":"flux-cpu","public_input_and_outputs_approved":True,
          "shot_id":id,"generation_request_id":row["generation_request_id"],"seed":row["seed"],"prompt":row["prompt"],
          "source":{"path":str(path.relative_to(ROOT)),"sha256":sha256(path)}}
    save(man,spec)
    return row,spec,man
def generate(id,out):
    row,spec,man=request(id)
    subprocess.run([sys.executable,"scripts/run_image_specialist.py","--project",D["project_id"],"--manifest",str(man.relative_to(ROOT)),"--request",row["request_id"],"--out",str(out)],check=True,timeout=1500)
    rec=json.loads((out/"receipt.json").read_text())
    job={"request_id":row["request_id"],"project_id":D["project_id"],"provider":"flux-cpu","source_commit":os.environ["GITHUB_SHA"],"source_sha256":spec["source"]["sha256"],"run_id":int(os.environ["GITHUB_RUN_ID"]),**{k:spec[k] for k in GENERATION_FIELDS}}
    verify_receipt(rec,job,out)
def audio_analysis(out):
    audio=out/"source.mp3";get_audio(audio)
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(audio)]))
    duration=float(probe["format"]["duration"])
    assert abs(duration-280.724892)<.1
    evidence=analyze_dsp(audio)
    evidence.update(source_sha256=sha256(audio),duration=duration,source="fresh native DSP; no reused analysis")
    save(out/"audio_analysis.json",evidence)
    audio.unlink()
    print("Original audio analysis",duration,evidence.get("bpm"),len(evidence["beat_positions_seconds"]))
def stage(visuals,analysis,out):
    import cv2
    out.mkdir(parents=True,exist_ok=True)
    evidence=json.loads((analysis/"audio_analysis.json").read_text())
    assert evidence["source_sha256"]==D["source_sha256"]
    assets={};receipts={}
    for row in D["visuals"]:
        id=row["id"];folder=visuals/("trip-image-"+id);rec=json.loads((folder/"receipt.json").read_text())
        _,spec,_=request(id)
        job={"request_id":row["request_id"],"project_id":D["project_id"],"provider":"flux-cpu","source_commit":os.environ["GITHUB_SHA"],"source_sha256":spec["source"]["sha256"],"run_id":int(os.environ["GITHUB_RUN_ID"]),**{k:spec[k] for k in GENERATION_FIELDS}}
        verify_receipt(rec,job,folder)
        # Keep original square candidate and create a deterministic 16:9 crop.
        pic=cv2.imread(str(folder/"generated.png"))
        assert pic is not None and pic.shape[:2]==(512,512)
        target=out/"images"/(id+".png");target.parent.mkdir(exist_ok=True)
        assert cv2.imwrite(str(target),pic[112:400,:,:])
        assets[id]={"path":str(target.relative_to(out)),"sha256":sha256(target)}
        receipts[id]={"receipt":rec,"crop_sha256":sha256(target),"original_sha256":sha256(folder/"generated.png"),"creative_status":"needs_review"}
    fps=D["fps"];total=round(evidence["duration"]*fps);seq=D["sequence"];beats=evidence["downbeat_positions_seconds"] or evidence["beat_positions_seconds"]
    edges=[0]
    for i in range(1,len(seq)):
        nominal=total*i/len(seq)
        options=[round(b*fps) for b in beats if abs(b*fps-nominal)<fps*1.6 and b*fps-edges[-1]>fps*4]
        edges.append(min(options,key=lambda b:abs(b-nominal)) if options else round(nominal))
    edges.append(total)
    shots=[]
    for i,id in enumerate(seq):
        zoom1,zoom2=(1.015,1.12) if i%2==0 else (1.15,1.035)
        fx=["FX2-LIGHT-001"] if id in {"radio","fire","window","dawn"} else ["FX2-ATM-001"]
        shots.append({"id":f"s{i+1:02d}","mode":"still_fx","seconds":(edges[i+1]-edges[i])/fps,"start_frame":edges[i],"image":assets[id],"fx_ids":fx,"camera_move":[[zoom1,.5,.5],[zoom2,.51,.49]]})
    d={"schema":"godrender.production.v1","fixture":False,"human_visual_approval":False,"fps":fps,"width":D["width"],"height":D["height"],
       "audio":{"path":"source.mp3","sha256":D["source_sha256"]},"audio_controls":evidence["audio_controls"],"shots":shots}
    save(out/"manifest.json",d);save(out/"visual_candidate_receipts.json",receipts);save(out/"edit_evidence.json",{"audio_source_sha256":D["source_sha256"],"cuts_frames":edges,"bpm":evidence["bpm"],"visual_sources":seq,"manifest_sha256":manifest_digest(d),"lyric_alignment":"not yet measured"})
    print("Native edit locked",len(shots),total,manifest_digest(d))
def worker(root,out,index):
    d=json.loads((root/"manifest.json").read_text())
    ed=json.loads((root/"edit_evidence.json").read_text())
    assert manifest_digest(d)==ed["manifest_sha256"]
    for shot in d["shots"][index::6]:
        assert sha256(root/shot["image"]["path"])==shot["image"]["sha256"]
        render_one(d,shot,root,out/shot["id"])
def finish(root,downloads,out):
    get_audio(root/"source.mp3")
    d=manifest_load(root/"manifest.json",root)
    shards=out.parent/"verified_shards";shards.mkdir(exist_ok=True)
    for folder in sorted(downloads.iterdir()):
        for shot in folder.iterdir():
            if shot.is_dir():
                if (shards/shot.name).exists():raise RuntimeError("duplicate shard")
                shutil.copytree(shot,shards/shot.name)
    rec=assemble(d,root,shards,out)
    film=out/"godrender_review.mp4"
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(film),"-f","null","-"],check=True)
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-show_format","-of","json",str(film)]))
    assert abs(float(probe["format"]["duration"])-280.724892)<.12
    assert int(next(s for s in probe["streams"] if s["codec_type"]=="video")["nb_read_frames"])==rec["frames_expected"]
    assert any(s["codec_type"]=="audio" for s in probe["streams"])
    assert not rec["production_complete"] and not rec["human_visual_approval"]
    save(out/"ffprobe.json",probe)
    for name in ("visual_candidate_receipts.json","edit_evidence.json"):shutil.copyfile(root/name,out/name)
    print("FULL SONG TECHNICAL WORKPRINT",rec["sha256"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["image","audio","stage","worker","finish"])
    for k in ("out","root","visuals","analysis","downloads"):p.add_argument("--"+k,type=Path)
    p.add_argument("--id");p.add_argument("--index",type=int)
    a=p.parse_args()
    if a.mode=="image":generate(a.id,a.out)
    elif a.mode=="audio":audio_analysis(a.out)
    elif a.mode=="stage":stage(a.visuals,a.analysis,a.out)
    elif a.mode=="worker":worker(a.root,a.out,a.index)
    else:finish(a.root,a.downloads,a.out)
