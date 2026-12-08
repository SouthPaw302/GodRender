"""Bounded still-camera paths and output-space FX regions for shot proofs."""
def _numbers(values, count):
    return isinstance(values, list) and len(values) == count and all(
        type(value) in (int, float) and -2 <= value <= 2 for value in values
    )


def validate(shot):
    move = shot.get("camera_move")
    regions = shot.get("fx_regions", {})
    if move is not None:
        if (shot.get("mode") != "still_fx" or shot.get("camera_hold")
                or not isinstance(move, list) or len(move) != 2
                or any(not _numbers(point, 3) or not (1 <= point[0] <= 1.25)
                       or any(not 0 <= center <= 1 for center in point[1:]) for point in move)):
            raise ValueError("camera move requires two bounded still-shot framings")
    if not isinstance(regions, dict) or any(key not in shot.get("fx_ids", []) for key in regions):
        raise ValueError("FX regions must refer to selected shot effects")
    for region in regions.values():
        if not isinstance(region, dict) or set(region) - {"roi", "strength", "opacity"}:
            raise ValueError("unsupported FX region setting")
        roi = region.get("roi")
        if (not _numbers(roi, 4) or not (0 <= roi[0] < roi[2] <= 1 and 0 <= roi[1] < roi[3] <= 1)
                or any(not _numbers([value], 1) or not 0 <= value <= 1 for value in (
                    region.get("opacity", 1), region.get("strength", .5)))):
            raise ValueError("FX region and gain must be bounded")


def camera(move, index, total, width, height):
    p = index / max(total - 1, 1)
    eased = p * p * (3 - 2 * p)
    zoom, cx, cy = (a + (b - a) * eased for a, b in zip(*move))
    margin = .5 / zoom
    x = width * (.5 - zoom * min(max(cx, margin), 1 - margin))
    y = height * (.5 - zoom * min(max(cy, margin), 1 - margin))
    return zoom, x, y


def region_apply(fx, effect, frame, ctx, region):
    import cv2

    height, width = frame.shape[:2]
    x0, y0, x1, y1 = region["roi"]
    # Composite only inside the authored region, even when the effect adapter ignores ROI.
    ys = slice(round(y0 * height), round(y1 * height))
    xs = slice(round(x0 * width), round(x1 * width))
    if ys.start == ys.stop or xs.start == xs.stop:
        raise ValueError("FX region covers no output pixels")
    effected = fx.apply_frame(effect, frame.copy(), ctx,
                              params={key: region[key] for key in ("roi", "strength") if key in region})
    opacity = region.get("opacity", 1)
    frame[ys, xs] = cv2.addWeighted(frame[ys, xs], 1 - opacity, effected[ys, xs], opacity, 0)
    return frame
