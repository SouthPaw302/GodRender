#!/usr/bin/env python3
"""Prepare hash-verified bounded input for the existing Wan specialist, then invoke it."""
import json,os,sys,subprocess,hashlib
from pathlib import Path
from PIL import Image
from revision2_depth import rows,sha
engine=Path(sys.argv[1]).resolve();source=Path(sys.argv[2]).resolve();aid=sys.argv[3];out=Path(sys.argv[4]).resolve()
assert subprocess.check_output(["git","-C",str(engine),"rev-parse","HEAD"],text=True).strip()=="514ae9945498abca7c295a589694444abda76939"
row=next(r for r in rows(source) if r["id"]==aid);original=source/row["path"];assert sha(original)==row["sha256"]
p=Path("projects/chinese-trip-hop/rev2-wan")/aid;p.mkdir(parents=True,exist_ok=True)
bounded=p/"source.jpg"
with Image.open(original) as im:
    im=im.convert("RGB");im.thumbnail((1024,1024),Image.Resampling.LANCZOS);im.save(bounded,quality=95)
prompt,shot={"art-13":("Locked camera, preserve the same painted woman and railway composition. Subtle natural blink, breathing, wind moves a few strands of hair and scarf. No face change, no new objects.","S003"),"art-28":("Locked camera, preserve original painted railway platform and woman. Distant illuminated train advances gently along rails, steam drifts behind it. Maintain train geometry and original composition.","S019")}[aid]
req=hashlib.sha256((aid+row["sha256"]+prompt).encode()).hexdigest()
job={"schema":"godrender.specialist-job.v1","project_id":"chinese-trip-hop","provider":"wan-cpu","public_input_and_outputs_approved":True,"shot_id":shot,"generation_request_id":req[:12],"seed":302,"prompt":prompt,"source":{"path":bounded.as_posix(),"sha256":sha(bounded)}}
mp=p/"job.json";mp.write_text(json.dumps(job))
env={**os.environ,"PYTHONPATH":str(engine)}
subprocess.run([sys.executable,str(engine/"scripts/run_motion_specialist.py"),"--project","chinese-trip-hop","--manifest",mp.as_posix(),"--request",req[:32],"--out",str(out)],env=env,check=True,timeout=1500)
sys.path.insert(0,str(engine));from general.reusable.tools.specialist_contract import verify_receipt
r=json.loads((out/"receipt.json").read_text());verify_receipt(r,r,out)
(out/"SOURCE_LINEAGE.json").write_text(json.dumps({"asset_id":aid,"original_sha256":row["sha256"],"bounded_sha256":sha(bounded),"original_path":row["path"],"model_candidate":True,"status":"VISUAL_REVIEW_REQUIRED","consumed_in_film":False},indent=2))
print("REV2 WAN CANDIDATE PASS",aid,r["outputs"])
