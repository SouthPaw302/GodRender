import hashlib,json,os,resource,shutil,subprocess,time
from pathlib import Path
OUT=Path("final-proof")
OUT.mkdir(exist_ok=True)
def sha(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def save(r):
    r["python_peak_rss_kib"]=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    (OUT/"receipt.json").write_text(json.dumps(r,indent=2,ensure_ascii=False)+"\n")
def guarded(r,fn):
    try:fn()
    except Exception as e:
        r.update(status="failed",error=f"{type(e).__name__}: {e}");save(r);raise
def run(args):
    subprocess.run([str(x) for x in args],check=True)
def download(repo,names,budget,r):
    from huggingface_hub import HfApi,snapshot_download
    info=HfApi().model_info(repo,files_metadata=True,token=False)
    fs={x.rfilename:x.size for x in info.siblings}
    if info.private or info.gated:raise RuntimeError("Gated/private model: no access bypass")
    names=names(fs) if callable(names) else names
    if not names or any(n not in fs or fs[n] is None for n in names):raise RuntimeError("Missing weight metadata")
    total=sum(fs[n] for n in names)
    if total>budget or shutil.disk_usage(Path.home()).free<total+2_000_000_000:raise RuntimeError("Download budget exceeded")
    r.update(model=repo,model_revision=info.sha,model_bytes=total,license=str(getattr(info.card_data,"license",None)),status="downloading");save(r)
    t=time.monotonic()
    root=Path(snapshot_download(repo,revision=info.sha,allow_patterns=names,token=False))
    r.update(download_seconds=time.monotonic()-t,weights=[{"file":n,"sha256":sha(root/n)} for n in names]);save(r)
    return root
