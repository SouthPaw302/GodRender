"""Apply canonical joins without shifting the approved cut or song timing."""
from __future__ import annotations

import subprocess
import tempfile


def transition_plan(items, shots):
    """Resolve explicit per-join assignments, allowing older locks to remain readable."""
    if not isinstance(items, list):
        raise ValueError("transitions must be a list")
    available = {shot_id: frames for shot_id, frames in shots[:-1]}
    plan = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        joins = item.get("joins", [])
        if not isinstance(joins, list) or any(not isinstance(join, dict) for join in joins):
            raise ValueError("transition joins must be a list of assignments")
        for join in joins:
            shot_id, frames = join.get("shot_id"), join.get("frames")
            if shot_id not in available or shot_id in plan:
                raise ValueError("transition must identify one unique outgoing shot before the final shot")
            if type(frames) is not int or not 2 <= frames <= min(120, available[shot_id]):
                raise ValueError(f"{shot_id}: transition must span 2–120 frames within the outgoing shot")
            if "params" in join and not isinstance(join["params"], dict):
                raise ValueError("transition parameters must be an object")
            plan[shot_id] = {"id": item["id"], "frames": frames, "params": join.get("params") or {}}
    return plan


def render_picture(clips, plan, *, width, height, fps, output, seed=302, ledger=None):
    import cv2
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext

    fx = FXExecutor(seed=seed, ledger_path=ledger, consumer="godrender_film_transitions")
    frame_index = 0
    evidence = []
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s",
           f"{width}x{height}", "-r", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
           "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", str(output)]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errors) as proc:
        try:
            for index, (shot_id, path, total) in enumerate(clips):
                join = plan.get(shot_id)
                incoming = None
                if join:
                    nxt = cv2.VideoCapture(str(clips[index+1][1]))
                    try:
                        ok, incoming = nxt.read()
                    finally:
                        nxt.release()
                    if not ok or incoming.shape[:2] != (height, width):
                        raise RuntimeError(f"{shot_id}: cannot decode the incoming transition frame")
                    evidence.append({"shot_id": shot_id, "incoming_shot_id": clips[index+1][0],
                                     "effect_id": join["id"], "frames": join["frames"],
                                     "start_frame": frame_index+total-join["frames"], "params": join["params"]})
                capture = cv2.VideoCapture(str(path))
                try:
                    for local_frame in range(total):
                        ok, frame = capture.read()
                        if not ok or frame.shape[:2] != (height, width):
                            raise RuntimeError(f"{shot_id}: invalid frame {local_frame} during film assembly")
                        if join and local_frame >= total-join["frames"]:
                            progress = (local_frame-total+join["frames"]+1)/join["frames"]
                            ctx = FXContext(t=frame_index/fps, duration=total/fps,
                                            frame_index=frame_index, fps=fps)
                            frame = fx.apply_transition(join["id"], frame, incoming, progress, ctx, join["params"])
                        proc.stdin.write(frame.tobytes())
                        frame_index += 1
                finally:
                    capture.release()
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.stdin.close()
        if proc.wait(timeout=120):
            errors.seek(0)
            raise RuntimeError("transition encoding failed: "+errors.read().decode(errors="replace")[-1000:])
    return evidence
