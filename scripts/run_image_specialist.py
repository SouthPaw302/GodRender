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
    FLUX_PROVIDER, FLUX_EDIT_PROVIDER, FLUX_PROVIDERS, FLUX_OUTPUT, FLUX_MEDIA, GENERATION_FIELDS, IMAGE_LIMIT,
    edit_media, source_limit,
    RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def image_metadata(path, expected=None):
    """Validate the entire PNG using the existing workstation FFmpeg dependency."""
    path = Path(path)
    expected=expected or FLUX_MEDIA
    width,height=expected["width"],expected["height"]
    if not 0 < path.stat().st_size <= IMAGE_LIMIT:
        raise ValueError("FLUX output exceeds the image limit")
    with path.open("rb") as f:
        header = f.read(33)
    if (header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR"
            or int.from_bytes(header[16:20], "big") != width
            or int.from_bytes(header[20:24], "big") != height
            or header[24:26] != bytes((8, 2))):
        raise ValueError("FLUX output must be an 8-bit RGB PNG at the declared dimensions")
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-i", str(path),
        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], timeout=30)
    if len(raw) != width*height*3 or max(raw)-min(raw)<20:
        raise ValueError("FLUX output is invalid or nearly uniform")
    return dict(expected)


def source_dimensions(path):
    info=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(path)],timeout=30))
    row=info["streams"][0];return int(row["width"]),int(row["height"])

def reference_size(path):
    w,h=source_dimensions(path)
    scale=min(1.0,1024/max(w,h))
    size=[max(256,round(v*scale/16)*16) for v in (w,h)]
    edit_media(size)
    if abs((size[0]/size[1])/(w/h)-1)>.04:raise ValueError("source aspect ratio cannot fit the bounded edit profile")
    return size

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
    provider_id=spec.get("provider")
    if provider_id not in FLUX_PROVIDERS:raise ValueError("not a FLUX request")
    name,digest = manifest(spec,args.project,provider_id)
    source = Path(name).resolve(strict=True)
    if project not in source.parents or not 0<source.stat().st_size<=source_limit(provider_id) or sha(source)!=digest:
        raise ValueError("FLUX source must match the approved project input")
    edit=provider_id==FLUX_EDIT_PROVIDER
    reference=None
    if edit:
        from PIL import Image
        expected=edit_media(spec["edit_size"])
        reference=Image.open(source).convert("RGB")
        w,h=expected["width"],expected["height"]
        if abs((w/h)/(reference.width/reference.height)-1)>.04:raise ValueError("edit would distort the source aspect ratio")
        reference=reference.resize((w,h),Image.Resampling.LANCZOS)
    else:
        if source.read_text(encoding="utf-8").strip()!=spec["prompt"].strip():raise ValueError("FLUX prompt mismatch")
        expected=FLUX_MEDIA;w,h=512,512
    config = provider(provider_id)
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
    conditioning={"image":reference} if edit else {}
    image=pipe(spec["prompt"].strip(),width=w,height=h,num_inference_steps=4,seed=spec["seed"],**conditioning).images[0].convert("RGB")
    generation_seconds=time.monotonic()-start
    pixels=np.asarray(image)
    if image.size!=(w,h) or not np.isfinite(pixels).all() or pixels.std()<5 or (edit and np.array_equal(pixels,np.asarray(reference))):
        raise ValueError("invalid or nearly uniform FLUX output")
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=False)
    output=out/FLUX_OUTPUT
    image.save(output)
    media=image_metadata(output,expected)
    receipt={"schema":RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
        "project_id":args.project,"request_id":args.request,"provider":provider_id,
        "source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
        "source_sha256":digest,"model_revision":config["revision"],"engine_sha256":sha(engine),
        "engine_revision":config["engine_revision"],"components":config["components"],
        "device":"CPU","steps":4,"media":media,"outputs":{FLUX_OUTPUT:sha(output)},
        "download_seconds":download_seconds,"compile_seconds":compile_seconds,
        "generation_seconds":generation_seconds,"peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        **{key:spec[key] for key in GENERATION_FIELDS}}
    if edit:
        receipt.update(operation="reference_image_edit",reference_sha256=digest,edit_size=spec["edit_size"],usage="noncommercial_evaluation",original_preserved=True)
    (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
    print("GODRENDER FLUX CANDIDATE PASS",json.dumps(receipt))


if __name__=="__main__":
    main()
