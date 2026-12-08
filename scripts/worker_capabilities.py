"""Measure actual runner and bind attempt to specialist output. No model execution."""
import argparse,json,os
from pathlib import Path
from general.reusable.tools import mesh_worker as m
from general.reusable.tools.specialist_contract import provider

def main():
    p=argparse.ArgumentParser();p.add_argument("command",choices=["capture","seal"]);p.add_argument("--file",type=Path,required=True);p.add_argument("--slot",default="worker");p.add_argument("--manifest",type=Path);p.add_argument("--receipt",type=Path)
    a=p.parse_args();run=int(os.environ["GITHUB_RUN_ID"]);attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]);commit=os.environ["GITHUB_SHA"];job=os.environ["GITHUB_JOB"];request=os.environ.get("GODRENDER_REQUEST_ID","")
    if a.command=="capture":
        a.file.parent.mkdir(parents=True,exist_ok=True)
        row=m.measure(a.file.parent,run_id=run,attempt=attempt,commit=commit,job=job,slot=a.slot,request=request)
        m.verify(row,run_id=run,attempt=attempt,commit=commit,request=request)
        if a.manifest and a.manifest.is_file():
            profile=provider(json.loads(a.manifest.read_text())["provider"])
            row["preflight"]=m.capacity(row,profile)
        a.file.write_text(json.dumps(row,sort_keys=True)+"\n");print(json.dumps(row))
    else:
        row=json.loads(a.file.read_text());m.verify(row,run_id=run,attempt=attempt,commit=commit,request=request,job=job)
        receipt=json.loads(a.receipt.read_text())
        if receipt["run_id"]!=run or receipt["source_commit"]!=commit or (request and receipt["request_id"]!=request):raise ValueError("receipt worker binding mismatch")
        receipt.update(run_attempt=attempt,worker_capability_sha256=m.file_sha(a.file))
        a.receipt.write_text(json.dumps(receipt,indent=2)+"\n")
if __name__=="__main__":main()
