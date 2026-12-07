import hashlib,json,resource,subprocess,time
from pathlib import Path
OUT=Path("post-proof")
OUT.mkdir(exist_ok=True)
def sha(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def save(r):
    r["peak_rss_kib"]=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (OUT/"receipt.json").write_text(json.dumps(r,indent=2,ensure_ascii=False)+"\n")
def run(cmd):
    subprocess.run([str(x) for x in cmd],check=True)
def model_files(repo,names,budget):
    from huggingface_hub import HfApi,snapshot_download
    info=HfApi().model_info(repo,files_metadata=True,token=False)
    files={x.rfilename:x.size for x in info.siblings}
    if info.private or info.gated or any(n not in files or files[n] is None for n in names):raise RuntimeError("Missing public model files")
    total=sum(files[n] for n in names)
    if total>budget:raise RuntimeError("Model size budget exceeded")
    start=time.monotonic()
    root=Path(snapshot_download(repo,revision=info.sha,allow_patterns=names,token=False))
    return root,{"model":repo,"model_revision":info.sha,"model_bytes":total,"download_seconds":round(time.monotonic()-start,3),"weights":[{"file":n,"sha256":sha(root/n)} for n in names]}
def ffmeta(p):
    return json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries","stream=width,height,nb_read_frames,r_frame_rate","-of","json",str(p)]))["streams"][0]
def guarded(r,fn):
    try:fn()
    except Exception as e:
        r.update(status="failed",error=f"{type(e).__name__}: {e}");save(r);raise
