"""Project-local adapter: immutable original -> registered FLUX edit -> WAN -> RIFE.
All derived requests are generated from tracked, authorized shot plans and hash-verified parent receipts.
No candidate is promoted to canon, and no audio or previous master is modified.
"""
import argparse,hashlib,json,os,subprocess,shutil
from pathlib import Path
from PIL import Image
from general.reusable.tools import specialist_contract as c
from general.reusable.tools import mesh_worker
from general.reusable.tools.mesh_scheduler import allocate
P=Path("projects/american-empire-scene02-new-edit")
O=Path("projects/american-empire/scene02")
PLAN=json.loads((P/"CLAIRE_STOCK_PLAN.json").read_text())
ORIG=json.loads((O/"PLAN.json").read_text())
ORDER=json.loads((P/"OPERATING_ORDER.json").read_text())
def save(p,x):p.write_text(json.dumps(x,indent=2)+"\n")
def run(*args):subprocess.run(list(map(str,args)),check=True)
def bind(task,provider,source,folder,prompt,**kw):
    c.require_opt_in(ORDER,provider)
    digest=c.sha(source)
    req=hashlib.sha256((os.environ["GITHUB_SHA"]+"\n"+task["id"]+"\n"+provider+"\n"+digest).encode()).hexdigest()[:32]
    spec={"schema":c.JOB_SCHEMA,"project_id":P.name,"provider":provider,"public_input_and_outputs_approved":True,"source":{"path":source.as_posix(),"sha256":digest},**kw}
    if provider in c.GENERATION_PROVIDERS:spec.update(shot_id=task["shot"],generation_request_id=req[:12],prompt=prompt,seed=task["seed"])
    manifest=folder/(provider+".json");save(manifest,spec);c.manifest(spec,P.name,provider)
    env=os.environ.copy();env["GODRENDER_REQUEST_ID"]=req
    return manifest,req,spec,env
def execute(task,provider,source,folder,out,prompt="",**kw):
    manifest,req,spec,env=bind(task,provider,source,folder,prompt,**kw)
    cap=folder/(provider+"-capability.json")
    subprocess.run(["python","scripts/worker_capabilities.py","capture","--file",str(cap),"--slot",task["id"],"--manifest",str(manifest)],env=env,check=True)
    if json.loads(cap.read_text()).get("preflight",{}).get("decision")=="blocked":raise RuntimeError("measured worker capacity blocked")
    script={"flux-edit-cpu":"scripts/run_image_specialist.py","wan-cpu":"scripts/run_motion_specialist.py","rife":"scripts/run_extra_specialist.py"}[provider]
    args=["python",script,"--project",P.name,"--manifest",str(manifest),"--request",req,"--out",str(out)]
    if provider=="rife":args+=["--provider","rife"]
    subprocess.run(args,env=env,check=True)
    receipt=json.loads((out/"receipt.json").read_text())
    expected={"project_id":P.name,"provider":provider,"request_id":req,"source_commit":os.environ["GITHUB_SHA"],"source_sha256":spec["source"]["sha256"],"run_id":int(os.environ["GITHUB_RUN_ID"])}
    expected.update({k:spec[k] for k in c.GENERATION_FIELDS if k in spec})
    if provider=="flux-edit-cpu":expected["edit_size"]=spec["edit_size"]
    if provider=="rife":expected["target_fps"]=spec["target_fps"]
    c.verify_receipt(receipt,expected,out)
    subprocess.run(["python","scripts/worker_capabilities.py","seal","--file",str(cap),"--receipt",str(out/"receipt.json")],env=env,check=True)
    receipt=json.loads((out/"receipt.json").read_text());expected["run_attempt"]=int(os.environ["GITHUB_RUN_ATTEMPT"]);c.verify_receipt(receipt,expected,out)
    shutil.copyfile(cap,out/"capability.json");shutil.copyfile(manifest,out/"request.json")
    return receipt
def stage(task,folder):
    a=next(a for a in ORIG["assets"] if a["id"]==task["hero"])
    parts=sorted((O/"staged").glob(a["id"]+".part*"));assert len(parts)==a["parts"]
    source=folder/"original.png"
    with source.open("wb") as f:
        for p in parts:
            assert subprocess.check_output(["git","cat-file","-t","HEAD:"+p.as_posix()],text=True).strip()=="blob"
            f.write(p.read_bytes())
    assert source.stat().st_size==a["bytes"] and c.sha(source)==a["sha256"]
    with Image.open(source) as im: assert im.size==(1672,941)
    return source,a
def plan(out):
    for provider in ["flux-edit-cpu","wan-cpu","rife"]:c.require_opt_in(ORDER,provider)
    assert "generated_continuation" in json.loads((P/"MEDIA_PLAN.json").read_text())["selected_capabilities"]
    shots={x["shot_id"] for x in json.loads((P/"SCRIPT.json").read_text())["entries"]}
    assert all(t["shot"] in shots for t in PLAN["tasks"])
    rows=[{"shot":t["shot"],"id":t["id"],"provider":"flux-edit-cpu","state":"ready","purpose":"required","model_bytes":c.provider("flux-edit-cpu")["model_bytes"],"downstream_count":2} for t in PLAN["tasks"]]
    admission=allocate(rows,workers=20)
    assert len(admission["admitted"])==len(rows)
    out.mkdir(parents=True);save(out/"admission.json",admission);save(out/"stock-plan.json",PLAN)
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("matrix="+json.dumps({"include":[{"task":t["id"]} for t in PLAN["tasks"]]},separators=(",",":"))+"\n")
def stock(task,out,folder):
    source,a=stage(task,folder)
    prompt=("Edit this exact existing graphic novel panel into the next animation-stock keyframe. "+task["edit"]+" Preserve Claire's face, dark hair, black robe, proportions, existing props, perspective, Paris apartment geometry, original framing, ink lines and amber/cyan lighting. No added objects, text, characters, or style change.")
    rec=execute(task,"flux-edit-cpu",source,folder,out,prompt,edit_size=[768,432])
    assert rec["source_sha256"]==a["sha256"]
    Image.open(source).convert("RGB").resize((768,432),Image.Resampling.LANCZOS).save(out/"reference.png")
    save(out/"lineage.json",{"original_sha256":a["sha256"],"stock_sha256":rec["outputs"]["generated.png"],"task":task,"usage":"noncommercial_evaluation","human_approval":False})
def motion(task,stockdir,out,folder):
    a=next(a for a in ORIG["assets"] if a["id"]==task["hero"])
    rec=json.loads((stockdir/"receipt.json").read_text());spec=json.loads((stockdir/"request.json").read_text())
    assert spec["source"]["sha256"]==a["sha256"] and spec["shot_id"]==task["shot"] and spec["seed"]==task["seed"]
    assert rec["source_commit"]==os.environ["GITHUB_SHA"] and rec["run_id"]==int(os.environ["GITHUB_RUN_ID"])
    expected={**rec,"provider":"flux-edit-cpu","source_sha256":a["sha256"],"edit_size":spec["edit_size"]}
    c.verify_receipt(rec,expected,stockdir)
    assert c.sha(stockdir/"capability.json")==rec["worker_capability_sha256"]
    src=stockdir/"generated.png";im=Image.open(src).convert("RGB");w,h=im.size
    x0,y0,x1,y1=a["subject_box"];cx=round((x0+x1)*w/2);cy=round((y0+y1)*h/2)
    # Crop around the character without stretching the widescreen art.
    side=min(w,h);left=max(0,min(w-side,cx-side//2));top=max(0,min(h-side,cy-side//2))
    crop=(left,top,left+side,top+side)
    cond=folder/"stock_crop.png";im.crop(crop).save(cond)
    out.mkdir(parents=True)
    prompt=task["motion"]+" Fixed camera. Same hand-drawn graphic novel character, same face, hair, clothes and room. Preserve ink lines, lighting, hands and existing objects. No morphing, new objects, zoom or shot change."
    wan=execute(task,"wan-cpu",cond,folder,out/"wan",prompt)
    video=folder/"wan.mp4";shutil.copyfile(out/"wan"/"motion.mp4",video)
    rife=execute(task,"rife",video,folder,out/"rife",target_fps=24)
    assert rife["source_sha256"]==wan["outputs"]["motion.mp4"]
    assert rife["media"]["fps"]==24 and rife["media"]["frames"]==27
    shutil.copyfile(cond,out/"stock_crop.png")
    save(out/"lineage.json",{"task":task,"original_sha256":a["sha256"],"stock_sha256":c.sha(src),"condition_sha256":c.sha(cond),"crop_xyxy":crop,"stock_size":[w,h],"wan_sha256":wan["outputs"]["motion.mp4"],"rife_sha256":rife["outputs"]["interpolated.mp4"],"duration_seconds":1.125,"candidate_only":True,"human_approval":False,"usage":"noncommercial_evaluation"})
def main():
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["plan","stock","motion"]);p.add_argument("--task");p.add_argument("--stock");p.add_argument("--out",required=True);a=p.parse_args();out=Path(a.out)
    if a.mode=="plan":plan(out);return
    task=next(t for t in PLAN["tasks"] if t["id"]==a.task)
    folder=P/"candidate_work"/task["id"];folder.mkdir(parents=True,exist_ok=False)
    if a.mode=="stock":stock(task,out,folder)
    else:motion(task,Path(a.stock),out,folder)
if __name__=="__main__":main()
