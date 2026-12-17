#!/usr/bin/env python3
"""Director-selected real-source opening proof; no creative approval claimed."""
from pathlib import Path
import argparse, hashlib, json, shutil, sys
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--evidence",type=Path,required=True)
    p.add_argument("--engine",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    sys.path.insert(0,str(a.engine))
    from render.godrender_runtime import manifest_load
    from general.reusable.tools.scene_coverage import draft,inventory,required,validate
    from subprocess import check_output
    assert check_output(["git","-C",str(a.engine),"rev-parse","HEAD"],text=True).strip()=="514ae9945498abca7c295a589694444abda76939"
    source=a.evidence/"restored"
    inv=json.loads((source/"SOURCE_INVENTORY.json").read_text())
    beat=json.loads((a.evidence/"beat-this.json").read_text())
    evidence=json.loads((a.evidence/"source_receipt.json").read_text())
    assert beat["engine"]=="beat_this_onnx"
    assert not beat["model_resolution"]["used_fallback"]
    assert beat["source_sha256"]==evidence["audio_sha256"]==inv["audio"]["sha256"]
    by_id={x["id"]:x for x in inv["images"]}
    beats=[float(v) for v in beat["beat_positions_seconds"]]
    fps=24
    bounds=[0]
    for aim in (4.8,9.6,14.4):
        valid=[v for v in beats if bounds[-1]/fps+3.0<=v<=bounds[-1]/fps+6.5]
        assert valid,"No measured beat available for proof boundary"
        bounds.append(round(min(valid,key=lambda v:abs(v-aim))*fps))
    a.out.mkdir(parents=True,exist_ok=True)
    def stage(row):
        q=Path(row["path"])
        assert not q.is_absolute() and ".." not in q.parts
        src=source/q
        assert sha(src)==row["sha256"]
        dst=a.out/q
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,dst)
        return {"path":q.as_posix(),"sha256":row["sha256"]}
    choices=[
        ("P001","art-15","railway establishing","FX2-ATM-021",[.18,.06,.96,.56],.24,[[1.01,.50,.50],[1.065,.52,.49]]),
        ("P002","art-05","radio and remembered song","FX2-LIGHT-001",[.02,.32,.60,.95],.25,[[1.025,.48,.52],[1.075,.46,.53]]),
        ("P003","art-13","traveler beside railway","FX2-ATM-021",[.48,.08,.98,.58],.23,[[1.015,.50,.50],[1.07,.49,.49]])]
    shots=[]
    for i,(sid,aid,role,fx,roi,opacity,move) in enumerate(choices):
        assert by_id[aid]["kind"]=="standalone"
        shots.append({"id":sid,"mode":"still_fx","seconds":(bounds[i+1]-bounds[i])/fps,
            "start_frame":bounds[i],"image":stage(by_id[aid]),"fx_ids":[fx],
            "camera_move":move,"fx_regions":{fx:{"roi":roi,"strength":.35,"opacity":opacity}}})
    cat=inventory()
    plans={}
    for shot in shots:
        needed=required(shot)
        dispositions={}
        for key,item in cat.items():
            if key in needed: continue
            if key.startswith("fx:"): why="This opening proof uses one localized approved effect; other FX are not part of this shot's treatment."
            elif key.startswith("backend:"): why="The selected original image uses the native still-FX backend; other render backends are not invoked in this proof."
            elif key.startswith("specialist:") or key.startswith("model:"): why="This proof animates existing supplied pixels; no specialist generation or model output is selected for this shot."
            elif key.startswith("planner:"): why="Director has explicitly selected source, framing and FX; model-generated scene planning is not invoked."
            elif key.startswith("workflow:"): why="Not an executed per-shot workflow for this bounded native still proof."
            else: why="Capability not consumed by this particular still-FX shot; separate upstream music analysis and source ingestion have their own receipts."
            dispositions[key]={"status":"excluded","reason":why}
        plan=draft(shot,dispositions)
        validate(plan,shot)
        plans[shot["id"]]=plan
    data={"schema":"godrender.production.v1","fps":fps,"width":1280,"height":720,"seed":302,
        "fixture":False,"human_visual_approval":False,"audio":stage(inv["audio"]),
        "shots":shots,"scene_coverage":plans}
    path=a.out/"manifest.json"
    path.write_text(json.dumps(data,indent=2)+"\n")
    manifest_load(path,a.out)
    (a.out/"proof_direction.json").write_text(json.dumps({"purpose":"Representative opening motion proof, not final cut",
        "runtime_commit":"514ae9945498abca7c295a589694444abda76939","source_analysis_sha256":sha(a.evidence/"beat-this.json"),
        "source_song_commit":evidence["source_commit"],"frame_boundaries":bounds,
        "cut_basis":"Nearest measured beat in bounded intervals; lyric timing not yet asserted",
        "roles":[{"shot":x[0],"asset":x[1],"role":x[2]} for x in choices]},indent=2)+"\n")
    for n in ("source_receipt.json","beat-this.json"):
        shutil.copy2(a.evidence/n,a.out/n)
    print("PROOF PLAN PASS",bounds)
if __name__=="__main__": main()
