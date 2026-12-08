"""Source-conditioned FLUX edit using the existing verified OpenVINO checkpoint.
Candidate only: never overwrite the original or claim creative approval."""
import argparse, hashlib, importlib.util, json, os, shutil, sys, time
from pathlib import Path
from PIL import Image
import numpy as np
from huggingface_hub import snapshot_download
from general.reusable.tools.specialist_contract import provider,sha,require_opt_in
from scripts.run_image_specialist import verify_components

def main():
    p=argparse.ArgumentParser()
    for k in ("hero","source","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args();base=Path("projects/american-empire")
    plan=json.loads((base/"scene02/PLAN.json").read_text())
    record=next(x for x in plan["assets"] if x["id"]==a.hero)
    path=Path(a.source)
    if sha(path)!=record["sha256"]:raise ValueError("original source hash mismatch")
    require_opt_in(json.loads((base/"OPERATING_ORDER.json").read_text()),"flux-cpu")
    config=provider("flux-cpu");engine=Path(os.environ["FLUX_ENGINE"])
    if sha(engine)!=config["engine_sha256"]:raise ValueError("unverified FLUX engine")
    if shutil.disk_usage(os.environ["RUNNER_TEMP"]).free<config["model_bytes"]+2000000000:raise RuntimeError("insufficient disk")
    root=Path(snapshot_download(config["model"],revision=config["revision"],token=False,allow_patterns=list(config["components"]),max_workers=2))
    verify_components(root,config)
    spec=importlib.util.spec_from_file_location("godrender_flux_engine",engine)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    pipe=module.OVFlux3KleinPipeline.from_pretrained(root,device="CPU",compile=True,ov_config={"INFERENCE_NUM_THREADS":min(4,os.cpu_count() or 1)})
    image=Image.open(path).convert("RGB")
    # Maintain original widescreen composition. Output is a smaller bounded edit candidate, not an upscale.
    reference=image.resize((768,432),Image.Resampling.LANCZOS)
    prompt="Create a restrained source-conditioned environmental variation of this exact Paris apartment graphic-novel panel. Preserve the exact composition, architecture, character identity, face, hands, clothes, line art, perspective and original amber-blue palette. Improve clarity of ink lines, fine material texture, atmospheric depth and subtle wet reflections in the environment. Keep the same objects and silhouettes. No new characters, text, objects, or framing changes. Remain a hand-drawn comic illustration, not a photograph."
    t=time.monotonic()
    candidate=pipe(prompt,image=reference,width=768,height=432,num_inference_steps=4,seed=302).images[0].convert("RGB")
    elapsed=time.monotonic()-t;arr=np.asarray(candidate);src=np.asarray(reference)
    if candidate.size!=(768,432) or arr.std()<5:raise ValueError("invalid edit output")
    if np.array_equal(arr,src):raise ValueError("identity-only result")
    out=Path(a.out);out.mkdir(parents=True,exist_ok=False)
    candidate.save(out/"edited.png");reference.save(out/"reference.png")
    receipt={"schema":"godrender.flux-reference-edit.v1","status":"technical_candidate","creative_status":"needs_review","usage":"noncommercial_evaluation","provider":"flux-cpu","operation":"image_reference_edit","hero":a.hero,"source_sha256":sha(path),"reference_sha256":sha(out/"reference.png"),"output_sha256":sha(out/"edited.png"),"source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),"model":config["model"],"model_revision":config["revision"],"engine_sha256":sha(engine),"device":"CPU","steps":4,"seed":302,"prompt":prompt,"resolution":[768,432],"generation_seconds":elapsed,"mean_absolute_pixel_change":float(np.mean(np.abs(arr.astype("float32")-src.astype("float32")))),"original_preserved":True}
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print(json.dumps(receipt))
if __name__=="__main__":main()
