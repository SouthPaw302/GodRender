"""Run the benchmarked Wan tiny profile for a single authorized still and authored prompt."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from general.reusable.tools.specialist_contract import (
    IMAGE_LIMIT, MOTION_OUTPUT, MOTION_PROVIDER, RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def motion_metadata(movie):
    data = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_type,width,height,nb_read_frames,r_frame_rate", "-of", "json", str(movie)], timeout=30,
    ))["streams"]
    expected = {"codec_type":"video", "width":256, "height":256, "r_frame_rate":"8/1", "nb_read_frames":"9"}
    if data != [expected]:
        raise ValueError("Wan output must contain exactly nine 256×256 frames at 8 fps")
    decoded = subprocess.check_output(
        ["ffmpeg","-v","error","-xerror","-i",str(movie),"-f","framemd5","-"], text=True, timeout=30,
    )
    hashes = [line.rsplit(",",1)[-1].strip() for line in decoded.splitlines() if line and not line.startswith("#")]
    if len(hashes)!=9 or len(set(hashes))<3:
        raise ValueError("Wan output is static or could not be fully decoded")
    return {"width":256,"height":256,"fps":8,"frames":9,"decoded_distinct_frames":len(set(hashes))}


def main():
    from PIL import Image, ImageOps
    from huggingface_hub import hf_hub_download

    parser=argparse.ArgumentParser()
    for key in ("project","manifest","request","out"):
        parser.add_argument("--"+key, required=True)
    args=parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{32}", args.request):
        raise ValueError("invalid request ID")
    spec=json.loads(Path(project_path(args.project,args.manifest,{".json"})).read_bytes())
    path,digest=manifest(spec,args.project,MOTION_PROVIDER)
    source=Path(path).resolve(strict=True)
    project=Path("projects",args.project).resolve(strict=True)
    if project not in source.parents or source.stat().st_size > IMAGE_LIMIT or sha(source)!=digest:
        raise ValueError("motion source failed path, size or hash verification")
    config=provider(MOTION_PROVIDER)
    if os.environ.get("WAN_REVISION")!=config["engine_revision"]:
        raise ValueError("unverified Wan CPU engine")
    work=Path(os.environ["RUNNER_TEMP"])
    if shutil.disk_usage(work).free<10_000_000_000:
        raise RuntimeError("insufficient runner disk for the pinned Wan components")
    with tempfile.TemporaryDirectory(dir=work) as temp:
        scratch=Path(temp)
        condition=scratch/"condition.png"
        with Image.open(source) as handle:
            if not (64<=min(handle.size)<=max(handle.size)<=1024):
                raise ValueError("condition still must be 64–1024 pixels on each side")
            ImageOps.fit(ImageOps.exif_transpose(handle).convert("RGB"),(256,256),
                         method=Image.Resampling.LANCZOS).save(condition)
        files=[]
        for component in config["components"]:
            file=Path(hf_hub_download(component["repo"],component["file"],revision=component["revision"],token=False))
            if sha(file)!=component["sha256"]:
                raise ValueError("Wan component hash verification failed")
            files.append(file)
        decoder=scratch/"taew2_2.safetensors"
        subprocess.run(["curl","--fail","--location","--max-time","120","--max-filesize","200000000",
                        config["decoder"]["url"],"-o",str(decoder)],check=True)
        if sha(decoder)!=config["decoder"]["sha256"]:
            raise ValueError("Wan decoder hash verification failed")
        raw=scratch/"motion.mp4"
        # Candidate-only controlled sampling experiment; preserve the existing tiny default.
        profile=os.environ.get("GODRENDER_WAN_PROFILE","tiny")
        profiles={"tiny":("4","3.0"),"stock-recovery":("8","8.0")}
        if profile not in profiles:
            raise ValueError("unregistered WAN sampling profile")
        steps,shift=profiles[profile]
        command=[os.environ["WAN_CLI"],"-M","vid_gen","--diffusion-model",str(files[0]),
                 "--t5xxl",str(files[1]),"--taesd",str(decoder),"-i",str(condition),
                 "-p",spec["prompt"],"-W","256","-H","256","--steps",steps,"--cfg-scale","1.0",
                 "--sampling-method","euler","--flow-shift",shift,"--video-frames","9","--fps","8",
                 "-s",str(spec["seed"]),"-t","4","--vae-tiling","-o",str(raw)]
        subprocess.run(command,check=True,timeout=(30 if profile=="stock-recovery" else 12)*60)
        meta=motion_metadata(raw)
        out=Path(args.out)
        out.mkdir(parents=True,exist_ok=False)
        shutil.copyfile(raw,out/MOTION_OUTPUT)
        receipt={
            "schema":RECEIPT_SCHEMA,"status":"technical_pass","creative_status":"needs_review",
            "request_id":args.request,"project_id":args.project,"provider":MOTION_PROVIDER,
            "source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
            "model_revision":config["revision"],"source_sha256":digest,"condition_sha256":sha(condition),
            "condition_transform":"exif_transpose_center_crop_lanczos_256x256",
            "outputs":{MOTION_OUTPUT:sha(out/MOTION_OUTPUT)},"media":meta,
            "sampling_profile":{"id":profile,"steps":int(steps),"flow_shift":float(shift),"cfg_scale":1.0,"sampler":"euler"},
            **{key:spec[key] for key in ("shot_id","generation_request_id","prompt","seed")},
        }
        (out/"receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
