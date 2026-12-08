"""Validate and sample the authored film clock and its measured audio controls."""
from __future__ import annotations

import bisect
import math


def clock(shot, fps):
    start = shot.get("start_frame", 0)
    if type(start) is not int or start < 0:
        raise ValueError("shot start_frame must be a nonnegative integer")
    return start / fps


def controls(document):
    if document is None:
        return None
    if not isinstance(document, dict) or document.get("source") != "decoded_pcm_rms_flux":
        raise ValueError("audio controls require measured RMS/flux evidence")
    rows = document.get("points")
    if not isinstance(rows, list) or not 2 <= len(rows) <= 144000:
        raise ValueError("audio control timeline has an invalid size")
    times, levels = [], []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid audio control point")
        values = tuple(row.get(key) for key in ("seconds", "energy", "transient"))
        if any(type(value) not in {int, float} or not math.isfinite(value) for value in values):
            raise ValueError("audio controls must be finite numbers")
        seconds, energy, transient = values
        if seconds < 0 or (times and seconds <= times[-1]) or not (0 <= energy <= 1 and 0 <= transient <= 1):
            raise ValueError("audio controls must be ordered and normalized")
        times.append(seconds)
        levels.append((energy, transient))
    return times, levels


def sample(curve, seconds, fallback):
    if curve is None:
        return fallback
    times, levels = curve
    index = bisect.bisect_right(times, seconds)
    if index == 0 or index == len(times):
        return levels[0] if index == 0 else levels[-1]
    weight = (seconds - times[index-1]) / (times[index] - times[index-1])
    return tuple(a + (b-a)*weight for a, b in zip(levels[index-1], levels[index]))
