"""Verified FLUX CPU still generation; output is a native review candidate, not source canon."""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from general.reusable.tools.specialist_contract import (
    FLUX_PROVIDER, FLUX_OUTPUT, FLUX_MEDIA, GENERATION_FIELDS, IMAGE_LIMIT,
    RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def image_metadata(path):
    """Validate the entire PNG using the existing workstation FFmpeg dependency."""
    path = Path(path)
    if not 0 < path.stat().st_size <= IMAGE_LIMIT:
        raise ValueError("FLUX output exceeds the image limit")
    with path.open("rb") as f:
        header = f.read(33)
    if (header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR"
            or int.from_bytes(header[16:20], "big") != 512
            or int.from_bytes(header[20:24], "big") != 512
            or header[24:26] != bytes((8, 2))):
        raise ValueError("FLUX output must be an 8-bit RGB 512x512 PNG")
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", str(path),
        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], timeout=30)
    if len(raw) != 512*512*3 or max(raw)-min(raw)<20:
        raise ValueError("FLUX output is invalid or nearly uniform")
    return dict(FLUX_MEDIA)


def verify_components(root, config):
    for name, digest in config["components"].items():
        if sha(root / name) != digest:
            raise ValueError("FLUX component hash mismatch: " + name)


def main():
    import resource
    from huggingface_hub import snapshot_download
    import numpy as np
    parser = argparse.ArgumentParser()
    for key in ("project", "manifest", "request", "out"):
        parser.add_argument("--"+key, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{32}", args.request):
        raise ValueError("invalid request ID")
    path = Path(project_path(args.project,args.manifest,{".json"})).resolve(strict=True)
    project = Path("projects",args.project).resolve(strict=True)
    if project not in path.parents or path.stat().st_size > 65536:
        raise ValueError("manifest escaped the selected project or exceeded its limit")
    spec = json.loads(path.read_bytes())
    name,digest = manifest(spec,args.project,FLUX_PROVIDER)
    source = Path(name).resolve(strict=True)
    if (project not in source.parents or source.stat().st_size>4096
            or sha(source)!=digest or source.read_text(encoding="utf-8").strip()!=spec["prompt"].strip()):
        raise ValueError("FLUX prompt must match the approved project text and request")
    config = provider(FLUX_PROVIDER)
    engine = Path(os.environ["FLUX_ENGINE"])
    if sha(engine)!=config["engine_sha256"]:
        raise ValueError("unverified FLUX inference engine")
    work = Path(os.environ["RUNNER_TEMP"])
    if shutil.disk_usage(work).free<config["model_bytes"]+2_000_000_000:
        raise RuntimeError("insufficient runner disk for FLUX")
    start = time.monotonic()
    root = Path(snapshot_download(config["model"],revision=config["revision"],token=False,
              allow_patterns=list(config["components"]),max_workers=2))
    verify_components(root,config)
    download_seconds=time.monotonic()-start
    module_spec=importlib.util.spec_from_file_location("godrender_flux_engine",engine)
    module=importlib.util.module_from_spec(module_spec)
    sys.modules[module_spec.name]=module
    module_spec.loader.exec_module(module)
    start=time.monotonic()
    pipe=module.OVFlux3KleinPipeline.from_pretrained(root,device="CPU",compile=True,
        ov_config={"INFERENCE_NUM_THREADS":min(4,os.cpu_count() or 1)})
    compile_seconds=time.monotonic()-start
    start=time.monotonic()
    image=pipe(spec["prompt"].strip(),width=512,height=512,num_inference_steps=4,seed=spec["seed"]).images[0].convert("RGB")
    generation_seconds=time.monotonic()-start
    pixels=np.asarray(image)
    if image.size!=(512,512) or not np.isfinite(pixels).all() or pixels.std()<5:
        raise ValueError("invalid or nearly uniform FLUX output")
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=False)
    output=out/FLUX_OUTPUT
    image.save(output)
    media=image_metadata(output)
    receipt={"schema":RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
        "project_id":args.project,"request_id":args.request,"provider":FLUX_PROVIDER,
        "source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
        "source_sha256":digest,"model_revision":config["revision"],"engine_sha256":sha(engine),
        "engine_revision":config["engine_revision"],"components":config["components"],
        "device":"CPU","steps":4,"media":media,"outputs":{FLUX_OUTPUT:sha(output)},
        "download_seconds":download_seconds,"compile_seconds":compile_seconds,
        "generation_seconds":generation_seconds,"peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        **{key:spec[key] for key in GENERATION_FIELDS}}
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
    print("GODRENDER FLUX CANDIDATE PASS",json.dumps(receipt))


if __name__=="__main__":
    main()
