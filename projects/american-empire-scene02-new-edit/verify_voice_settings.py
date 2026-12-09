import json,subprocess,hashlib,os
from pathlib import Path
P=Path("projects/american-empire-scene02-new-edit")
lock=json.loads(Path("projects/american-empire/VOICE_SETTINGS.json").read_text())
registry=json.loads(Path("general/reusable/intelligence/SPECIALIST_REGISTRY.json").read_text())["providers"]
for profile in lock["characters"].values():
    assert next(x for x in registry if x["id"]==profile["provider"])==profile["model"]
    assert subprocess.check_output(["git","rev-parse","HEAD:"+profile["script"]],text=True).strip()==profile["script_git_blob"]
dialogue=json.loads((P/"DIALOGUE_REVISION.json").read_text())["dialogue"]
assert len(dialogue)==15
matrix={"include":[{"speaker":name,"provider":p["provider"]} for name,p in lock["characters"].items() if not os.environ.get("SPEAKER_FILTER") or name==os.environ["SPEAKER_FILTER"]]}
with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("matrix="+json.dumps(matrix,separators=(",",":"))+"\n")
