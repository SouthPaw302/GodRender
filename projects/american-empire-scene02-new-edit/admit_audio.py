import hashlib,json,os,subprocess
from pathlib import Path
from general.reusable.tools import specialist_contract as c
from general.reusable.tools.mesh_scheduler import allocate
P="projects/american-empire-scene02-new-edit"
plan=json.loads(Path(P,"AUDIO_CUES.json").read_text())
order=json.loads(Path(P,"OPERATING_ORDER.json").read_text())
rows=[]
for x in plan["tasks"]:
    spec=json.loads(Path(x["manifest"]).read_text())
    c.require_opt_in(order,x["provider"])
    source,digest=c.manifest(spec,"american-empire-scene02-new-edit",x["provider"])
    for path in (x["manifest"],source):
        assert subprocess.check_output(["git","cat-file","-t","HEAD:"+path],text=True).strip()=="blob",path
    assert c.sha(Path(source))==digest,source
    rows.append({"shot":x["id"],"id":x["id"],"provider":x["provider"],"state":"ready","purpose":"required","model_bytes":None,"downstream_count":1})
admission=allocate(rows,workers=10)
assert len(admission["admitted"])==len(plan["tasks"])
byid={x["id"]:x for x in plan["tasks"]}
matrix={"include":[{"cue":v["task_id"],"provider":v["provider"],"manifest":byid[v["task_id"]]["manifest"]} for v in admission["admitted"]]}
out=Path(os.environ["RUNNER_TEMP"])/"audio-plan"
out.mkdir(exist_ok=False)
(out/"admission.json").write_text(json.dumps(admission,indent=2))
(out/"cue-plan.json").write_text(json.dumps(plan,indent=2))
with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("matrix="+json.dumps(matrix,separators=(",",":"))+"\n")
