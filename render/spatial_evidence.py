"""Apply reviewed, source-aligned spatial sidecars to a native still proof."""
from __future__ import annotations

import hashlib
from importlib import import_module


def prepare(source, evidence):
    import cv2
    import numpy as np
    from general.reusable.tools.specialist_contract import IMAGE_OUTPUTS

    ops = import_module("general.reusable.depth-parallax-25d.depth_parallax_25d")
    height, width = source.shape[:2]
    depth, alpha = None, None
    for provider_id, (path, receipt) in evidence.items():
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != receipt["outputs"][IMAGE_OUTPUTS[provider_id]]:
            raise ValueError("spatial input bytes changed after review")
        pixels = cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if pixels is None or pixels.shape != (height, width) or (receipt["height"], receipt["width"]) != (height, width):
            raise ValueError("spatial input dimensions do not match the source still")
        if provider_id == "depth-anything":
            if pixels.dtype != np.uint16 or receipt["pixel_convention"] != "relative_inverse_depth_near_is_high":
                raise ValueError("expected normalized 16-bit relative inverse depth")
            depth = pixels.astype(np.float32)/65535
        elif provider_id == "sam2":
            if (pixels.dtype != np.uint8 or not np.isin(pixels, (0, 255)).all()
                    or receipt["pixel_convention"] != "binary_mask_foreground_is_255"):
                raise ValueError("expected a binary source-aligned subject mask")
            alpha = ops.signed_distance_alpha(pixels)[..., None]

    def move(frame, tx, ty, zoom):
        if depth is not None:
            moved = ops.warp_depth(frame, depth, -tx*2, -ty*2, zoom)
        else:
            matrix = np.float32([[zoom, 0, tx-width*(zoom-1)/2], [0, zoom, ty-height*(zoom-1)/2]])
            moved = cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REFLECT101)
        if alpha is not None:
            moved = np.rint(moved*(1-alpha)+frame*alpha).astype(np.uint8)
        return moved

    return move
