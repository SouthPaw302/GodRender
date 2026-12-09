"""External stock -> registered WAN -> RIFE; candidate-only, no master changes."""
import argparse, json, shutil
from pathlib import Path
from PIL import Image
from claire_stock import P, c, execute, save
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    args=ap.parse_args()
    plan=json.loads((P/"EXTERNAL_STOCK_MOTION.json").read_text())
    task=next(t for t in plan["tasks"] if t["id"]==args.task)
    src=Path(task["source"])
    assert src.stat().st_size==task["bytes"] and c.sha(src)==task["sha256"]
    folder=P/"candidate_work"/task["id"]
    folder.mkdir(parents=True,exist_ok=False)
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=False)
    cond=folder/"stock_crop.png"
    with Image.open(src) as im:
        assert im.size==(1672,941)
        im.convert("RGB").crop(tuple(task["crop"])).save(cond)
    prompt=task["motion"]+" Fixed camera. Same adult woman, face, dark curly hair, black silk robe and apartment. Preserve graphic novel linework and amber/cyan light. No new objects, characters, camera movement or morphing."
    wan=execute(task,"wan-cpu",cond,folder,out/"wan",prompt)
    vid=folder/"wan.mp4"
    shutil.copyfile(out/"wan"/"motion.mp4",vid)
    rife=execute(task,"rife",vid,folder,out/"rife",target_fps=24)
    assert rife["source_sha256"]==wan["outputs"]["motion.mp4"]
    assert rife["media"]["fps"]==24 and rife["media"]["frames"]==27
    shutil.copyfile(cond,out/"stock_crop.png")
    save(out/"lineage.json",{"task":task,"source_sha256":c.sha(src),"condition_sha256":c.sha(cond),"wan_sha256":wan["outputs"]["motion.mp4"],"rife_sha256":rife["outputs"]["interpolated.mp4"],"candidate_only":True,"human_approval":False,"duration_seconds":1.125,"usage":"noncommercial_evaluation","flux_disposition":"not_run: directly supplied external still; no false FLUX receipt"})
if __name__=="__main__": main()
