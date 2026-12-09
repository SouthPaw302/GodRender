import json,os,hashlib,subprocess,sys
from pathlib import Path
from scripts.run_audio_specialist import qwen,audio_metadata
from scripts.run_extra_specialist import fish
from general.reusable.tools.specialist_contract import provider,sha
P=Path("projects/american-empire-scene02-new-edit")
profile=json.loads(Path("projects/american-empire/VOICE_SETTINGS.json").read_text())["characters"][os.environ["SPEAKER"]]
assert profile["provider"]==os.environ["PROVIDER"]
config=provider(profile["provider"])
assert config["revision"]==profile["model"]["revision"] and config["components"]==profile["model"]["components"]
rows=[x for x in json.loads((P/"DIALOGUE_REVISION.json").read_text())["dialogue"] if x["speaker"]==os.environ["SPEAKER"]]
out=Path(os.environ["RUNNER_TEMP"])/"specialist-output"
if len(sys.argv)==1:
    out.mkdir(exist_ok=False)
    for row in rows:
        subprocess.run([sys.executable,__file__,row["id"]],check=True,timeout=1500)
    assert len(list(out.glob("*.wav")))==len(rows)
    assert len(list(out.glob("*.json")))==len(rows)
    raise SystemExit(0)
assert len(sys.argv)==2
rows=[row for row in rows if row["id"]==sys.argv[1]]
assert len(rows)==1 and out.is_dir()
for cue in rows:
    dest=out/(cue["id"]+".wav")
    text=cue["text"]
    if profile["provider"]=="fish-s2":
        src=out/(cue["id"]+".txt");src.write_text(text,encoding="utf-8")
        fish(config,src,{},dest)
    else:
        qwen(config,text,profile["language"],dest)
    media=audio_metadata(dest)
    receipt={"cue":cue["id"],"speaker":cue["speaker"],"text":text,"provider":profile["provider"],"model_revision":config["revision"],"settings_source_commit":"9888c18e5c2d0ad3ec54ff399d9fe805e1b87e4b","source_run":47977933642,"run_id":int(os.environ["GITHUB_RUN_ID"]),"source_commit":os.environ["GITHUB_SHA"],"media":media,"sha256":sha(dest),"slot_seconds":cue["end"]-cue["start"],"creative_approval":False}
    (out/(cue["id"]+".json")).write_text(json.dumps(receipt,indent=2))
    print(json.dumps(receipt))
