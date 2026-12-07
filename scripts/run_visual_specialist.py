"""Generate hash-bound depth and object mask candidates from public project stills."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from general.reusable.tools.specialist_contract import (
    IMAGE_LIMIT, IMAGE_OUTPUTS, RECEIPT_SCHEMA, manifest, project_path, provider, sha,
)


def normalized_depth(raw):
    import numpy as np

    if not np.isfinite(raw).all():
        raise ValueError("non-finite depth prediction")
    near, far = np.percentile(raw, [2, 98])
    if far <= near:
        raise ValueError("invalid constant depth prediction")
    return np.rint(np.clip((raw-near)/(far-near), 0, 1)*65535).astype(np.uint16)


def depth_map(image, root):
    import torch
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    processor = AutoImageProcessor.from_pretrained(root, local_files_only=True, use_fast=False)
    model = AutoModelForDepthEstimation.from_pretrained(root, local_files_only=True).eval()
    with torch.inference_mode():
        prediction = model(**processor(images=image, return_tensors="pt")).predicted_depth
        raw = torch.nn.functional.interpolate(prediction.unsqueeze(1), size=image.shape[:2],
                                               mode="bicubic", align_corners=False)[0, 0].numpy()
    return normalized_depth(raw)


def subject_mask(image, weights, box):
    import numpy as np
    import torch
    from sam2.build_sam import build_sam2
    from sam2.sam2_image_predictor import SAM2ImagePredictor

    model = build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml", str(weights), device="cpu",
                       apply_postprocessing=False)
    predictor = SAM2ImagePredictor(model, max_hole_area=0, max_sprinkle_area=0)
    with torch.inference_mode():
        predictor.set_image(image)
        masks, scores, _ = predictor.predict(box=np.asarray(box, dtype=np.float32), multimask_output=True)
    candidates = [(score, mask) for score, mask in zip(scores, masks) if mask.any() and not mask.all()]
    if not candidates:
        raise ValueError("SAM did not return a nontrivial mask")
    return max(candidates, key=lambda pair:pair[0])[1].astype(np.uint8)*255


def main():
    import cv2
    from huggingface_hub import snapshot_download

    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--provider", choices=IMAGE_OUTPUTS, required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--request", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{32}", args.request):
        raise ValueError("invalid specialist request ID")
    doc = json.loads(Path(project_path(args.project, args.manifest, {".json"})).read_bytes())
    source_path, source_hash = manifest(doc, args.project, args.provider)
    source = Path(source_path).resolve(strict=True)
    project = Path("projects", args.project).resolve(strict=True)
    if project not in source.parents or source.stat().st_size > IMAGE_LIMIT or sha(source) != source_hash:
        raise ValueError("source escapes its project or fails size/hash validation")
    image = cv2.imread(str(source), cv2.IMREAD_COLOR)
    if image is None or min(image.shape[:2]) < 64 or max(image.shape[:2]) > 1024:
        raise ValueError("visual specialist source must decode and be 64–1024 pixels per side")
    height, width = image.shape[:2]
    box = doc.get("box_xyxy")
    if args.provider == "sam2" and (box[2] > width or box[3] > height):
        raise ValueError("SAM box exceeds the decoded source bounds")
    image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    config = provider(args.provider)
    names = list(config["components"])
    if args.provider == "depth-anything":
        names.extend(["config.json", "preprocessor_config.json"])
    root = Path(snapshot_download(config["model"], revision=config["revision"], token=False, allow_patterns=names))
    for name, digest in config["components"].items():
        if sha(root/name) != digest:
            raise ValueError(f"model component failed verification: {name}")
    if args.provider == "depth-anything":
        pixels = depth_map(image, root)
        coordinate_kind = "relative_inverse_depth_near_is_high"
    else:
        if os.environ.get("SAM_REVISION") != config["engine_revision"]:
            raise ValueError("unverified SAM source revision")
        pixels = subject_mask(image, root/names[0], box)
        coordinate_kind = "binary_mask_foreground_is_255"
    args.out.mkdir(parents=True, exist_ok=False)
    name = IMAGE_OUTPUTS[args.provider]
    output = args.out / name
    if pixels.shape != (height, width) or not cv2.imwrite(str(output), pixels):
        raise ValueError("visual sidecar does not align with the decoded source")
    receipt = {
        "schema": RECEIPT_SCHEMA, "status": "technical_pass", "creative_status": "needs_review",
        "request_id": args.request, "project_id": args.project, "provider": args.provider,
        "source_commit": os.environ["GITHUB_SHA"], "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "source_sha256": source_hash, "model_revision": config["revision"],
        "width": width, "height": height, "pixel_convention": coordinate_kind,
        "box_xyxy": box if args.provider == "sam2" else None, "outputs": {name:sha(output)},
    }
    (args.out/"receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
