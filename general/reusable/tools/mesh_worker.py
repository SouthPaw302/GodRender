"""Worker measurement and recovery contracts adapted from NeuralMesh stage 24.
Source: SouthPaw302/NeuralMesh@35f0d23a4eb0d45d3e423d1c741532cbcb04c719.
Actual hosted runner observations are not reservations for another runner.
"""
from __future__ import annotations
import os,platform,re,shutil,time,json,hashlib
from pathlib import Path

SCHEMA="godrender.worker-capability.v1"
MAX_ATTEMPTS=2
RETRYABLE={"failure","timed_out","startup_failure"}
def measure(directory,*,run_id,attempt,commit,job,slot,request=""):
    memory={}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name,_,rest=line.partition(":")
        if name in {"MemTotal","MemAvailable"}:memory[name]=int(rest.split()[0])*1024
    ram=memory["MemTotal"];available=memory["MemAvailable"]
    limit=Path("/sys/fs/cgroup/memory.max")
    used=Path("/sys/fs/cgroup/memory.current")
    if limit.is_file() and used.is_file():
        cap=limit.read_text().strip()
        if cap!="max":
            ram=min(ram,int(cap));available=min(available,max(0,int(cap)-int(used.read_text())))
    cpus=len(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else os.cpu_count()
    quota=Path("/sys/fs/cgroup/cpu.max")
    if quota.is_file():
        q,period=quota.read_text().split()
        if q!="max":cpus=min(cpus,max(1,int(q)//int(period)))
    return {"schema":SCHEMA,"run_id":run_id,"attempt":attempt,"commit":commit,"job":job,"slot":slot,"request_id":request,
            "arch":platform.machine(),"platform":platform.system(),"cpus":cpus,"ram_bytes":ram,
            "available_ram_bytes":available,"free_disk_bytes":shutil.disk_usage(directory).free,
            "measured_at":int(time.time())}

def verify(row,*,run_id,attempt,commit,request=None,job=None):
    if row.get("schema")!=SCHEMA or row.get("run_id")!=run_id or row.get("attempt")!=attempt or row.get("commit")!=commit:
        raise ValueError("worker measurement not bound to this exact run attempt")
    if request is not None and row.get("request_id")!=request:raise ValueError("worker request mismatch")
    if job is not None and row.get("job")!=job:raise ValueError("worker job mismatch")
    if not re.fullmatch(r"[a-f0-9]{40}",str(commit)):raise ValueError("invalid commit")
    for key in ("run_id","attempt","cpus","ram_bytes","free_disk_bytes","measured_at"):
        if type(row.get(key)) is not int or row[key]<=0:raise ValueError("invalid worker metric: "+key)
    if type(row.get("available_ram_bytes")) is not int or not 0<=row["available_ram_bytes"]<=row["ram_bytes"]:
        raise ValueError("invalid available memory")
    for key in ("arch","platform","job","slot"):
        if not isinstance(row.get(key),str) or not row[key] or len(row[key])>128:raise ValueError("invalid worker identity")
    return row

def capacity(row,profile,*,disk_reserve=512*1024**2):
    """Use declared download size only as a disk lower bound, never as a RAM estimate."""
    size=profile.get("model_bytes")
    if size is None:return {"decision":"unknown","reason":"no registered model download size"}
    if type(size) is not int or size<=0:raise ValueError("invalid registered model size")
    if row["free_disk_bytes"]<size+disk_reserve:return {"decision":"blocked","reason":"insufficient measured disk for model and reserve"}
    return {"decision":"disk_preflight_pass","reason":"disk lower bound passed; runtime RAM demand still unverified"}

def retry_decision(run,*,has_import=False,pending_attempt=None,supported=True):
    attempt=run.get("run_attempt")
    if not supported:return "unsupported_revision"
    if has_import:return "review_or_import_exists"
    if type(attempt) is not int or attempt<1:return "attempt_unknown"
    if pending_attempt is not None and attempt<=pending_attempt:return "retry_unconfirmed"
    if run.get("status")!="completed":return "in_progress"
    if run.get("conclusion") not in RETRYABLE:return "not_retryable"
    if attempt>=MAX_ATTEMPTS:return "exhausted"
    return "eligible"

def artifact_name(request,attempt):
    if not re.fullmatch(r"[a-f0-9]{32}",request) or type(attempt) is not int or attempt<1:
        raise ValueError("invalid artifact identity")
    return "godrender-specialist-"+request+("-a"+str(attempt) if attempt>1 else "")

def file_sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
