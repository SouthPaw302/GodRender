"""Reconcile six independent CPU renders; never label technical metrics as visual quality."""
import json, hashlib, shutil, subprocess, os
from pathlib import Path
out=Path("comparison")
out.mkdir(exist_ok=True)
variants=["full-256-9","tiny-256-9","tiny-512-9","tiny-512-25","tiny-512-25-alt","full-512-9"]
rows=[]
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def run(args):
    subprocess.run(args,check=True)
for variant in variants:
    folder=Path("results")/("wan-swarm-"+variant)
    p=folder/"receipt.json"
    row=json.loads(p.read_text()) if p.exists() else {"variant":variant,"status":"missing_receipt"}
    video=folder/"neural.mp4"
    if row.get("status")=="technical_pass":
        if not video.exists() or sha(video)!=row["video_sha256"]:
            row["status"]="hash_mismatch"
        else:
            shutil.copyfile(video,out/(variant+".mp4"))
    rows.append(row)
(out/"summary.json").write_text(json.dumps(rows,indent=2))
table=["| Variant | Status | Inference (s) | Peak RSS (KiB) | Reference MAE (lower is closer, not quality) |","|---|---|---:|---:|---:|"]
for r in rows:
    table.append("| "+" | ".join(str(r.get(k,"—")) for k in ("variant","status","inference_seconds","peak_rss_kib","first_frame_reference_mae"))+" |")
report="## Wan CPU swarm\n\n"+"\n".join(table)+"\n\nVisual review required; no automatic winner.\n"
(out/"comparison.md").write_text(report)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(report)
baseline=Path("baseline/preview.mp4")
if sha(baseline)!="3aed1b8ec77eed5952b006b1edbcc824d80257ea1cbc197e59f2ba8dbf02c033":
    raise RuntimeError("Control mismatch")
shutil.copyfile(baseline,out/"ffmpeg-control.mp4")
passed=[r for r in rows if r.get("status")=="technical_pass"]
if not passed:
    raise RuntimeError("No technically valid neural renders")
# Compare at common scale, speed and duration; hold last frame, never imply interpolated neural frames.
for r in passed:
    name=r["variant"]
    duration=r["frames"]/r["fps"]
    run(["ffmpeg","-v","error","-y","-i",str(baseline),"-i",str(out/(name+".mp4")),
         "-filter_complex","[0:v]scale=512:512,fps=24[a];[1:v]scale=512:512,fps=24[b];[a][b]hstack=inputs=2:shortest=1[v]",
         "-map","[v]","-t",str(min(3,duration)),"-c:v","libx264","-pix_fmt","yuv420p",str(out/(name+"-vs-ffmpeg.mp4"))])
