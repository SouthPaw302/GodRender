"""LTX character proof: original still -> bounded CPU candidate; never automatic master admission."""
import json,os,sys,hashlib,subprocess
from pathlib import Path
import cv2
from render_revision import shots
from render_native_workprint import PROJECT,MEDIA,WORK,stage,sha
from general.reusable.tools import specialist_contract as c
PROMPTS={
"S031":"The same illustrated woman looks toward the moonlit harbor. Subtle breathing, slight head movement and loose hair moves gently in the coastal wind. Preserve face, anatomy, costume, composition, painted illustration and background. Locked camera, no new objects.",
"S036":"The same illustrated musician performs naturally, small purposeful arm and shoulder movement in rhythm, stable face and hands, preserve instrument, costume, warm lighting and painted style. Fixed camera, no new objects.",
"S043":"The same illustrated dancing couple gently shifts weight, natural restrained shoulder and fabric motion, preserve both faces, hands, costumes, original framing and painted style. Fixed camera, no new people."
}
sid=sys.argv[1];assert sid in PROMPTS
c.require_opt_in(json.loads((PROJECT/"OPERATING_ORDER.json").read_text()),"ltx-cpu")
stage()
row=next(x for x in shots() if x["id"]==sid);source=MEDIA/row["name"];assert sha(source)==row["sha256"] and source.suffix==".png"
im=cv2.imread(str(source));assert im is not None
h,w=im.shape[:2];scale=min(1,1024/max(h,w))
prepared=PROJECT/"ltx-proof-inputs"/(sid+".png");prepared.parent.mkdir(exist_ok=True)
assert cv2.imwrite(str(prepared),cv2.resize(im,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA))
request=hashlib.sha256((sid+row["sha256"]+os.environ["GITHUB_SHA"]).encode()).hexdigest()
spec={"schema":c.JOB_SCHEMA,"project_id":PROJECT.name,"provider":"ltx-cpu","public_input_and_outputs_approved":True,"shot_id":sid,"generation_request_id":request[:12],"seed":302+int(sid[1:]),"prompt":PROMPTS[sid],"source":{"path":prepared.relative_to(Path.cwd()).as_posix(),"sha256":sha(prepared)}}
manifest=prepared.with_suffix(".json");manifest.write_text(json.dumps(spec,indent=2))
out=WORK/"ltx-output"
subprocess.run([sys.executable,"scripts/run_extra_specialist.py","--provider","ltx-cpu","--project",PROJECT.name,"--manifest",manifest.relative_to(Path.cwd()).as_posix(),"--request",request[:32],"--out",str(out)],check=True,timeout=1800)
receipt=json.loads((out/"receipt.json").read_text());c.verify_receipt(receipt,receipt,out)
assert receipt["source_sha256"]==sha(prepared)
(out/"SOURCE_BINDING.json").write_text(json.dumps({"shot":sid,"original_source":row["name"],"original_sha256":row["sha256"],"prepared_sha256":sha(prepared),"prepared_dimensions":[round(w*scale),round(h*scale)],"candidate_sha256":sha(out/"motion.mp4"),"admission":"requires visual review; not automatically admitted"},indent=2))
import shutil
shutil.copy2(prepared,out/"conditioning.png");shutil.copy2(manifest,out/"request.json")
print("LTX CHARACTER PROOF PASS",sid,receipt["media"],sha(out/"motion.mp4"),flush=True)
