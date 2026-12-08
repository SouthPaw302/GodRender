"""New Scene 02: exact Drive artwork, fresh native spatial/FLUX and Godot production."""
import argparse,hashlib,json,os,runpy,shutil,subprocess
from pathlib import Path
import cv2,numpy as np
from general.reusable.tools.scene_planner import choice,compile_plan
from general.reusable.tools.scene_coverage import inventory,required,receipt as reconcile
from general.reusable.tools.mesh_scheduler import allocate
from general.reusable.tools.execution_ledger import verify_coverage
from render.godrender_runtime import render_one,SCHEMA,sha256,manifest_load
ROOT=Path("projects/american-empire/scene02")
PLAN=json.loads((ROOT/"PLAN.json").read_text())
CINEMA=json.loads((ROOT/"CINEMATOGRAPHY_PLAN.json").read_text())
for shot in PLAN["shots"]:
    shot.update(next(x for x in CINEMA["shots"] if x["id"]==shot["id"]))
ASSETS={a["id"]:a for a in PLAN["assets"]}
W,H=PLAN["width"],PLAN["height"]
def dump(path,data):Path(path).write_text(json.dumps(data,indent=2)+"\n")
def stage(hero,out):
    a=ASSETS[hero];out.mkdir(parents=True,exist_ok=True);p=out/a["file"]
    parts=sorted((ROOT/"staged").glob(hero+".part*"))
    assert len(parts)==a["parts"],"missing source pieces"
    with p.open("wb") as f:
        for part in parts:f.write(part.read_bytes())
    assert p.stat().st_size==a["bytes"] and sha256(p)==a["sha256"],"source hash mismatch"
    assert cv2.imread(str(p)).shape[:2]==(941,1672)
    return p
def choices_for(s):
    a=ASSETS[s["hero"]];outside=a["system"]==3
    return {"A":{"rain_strength":1.16 if outside else .94,"haze_strength":.8 if outside else .48,"variant_weight":.24 if a["flux"] else 0.0,"reflection_strength":.8,"practical_strength":.68},
            "B":{"rain_strength":1.38 if outside else 1.08,"haze_strength":.94 if outside else .60,"variant_weight":.30 if a["flux"] else 0.0,"reflection_strength":.95,"practical_strength":.79}}
def planning(out):
    from scripts.scene_model_choice import QwenChooser
    chooser=QwenChooser()
    decisions={s["id"]:choice(s["id"],s["direction"],choices_for(s),chooser) for s in PLAN["shots"]}
    rows=[{"shot":a["id"],"id":"native-godot","provider":"godot","state":"ready","purpose":"required","model_bytes":None,"downstream_count":1} for a in PLAN["assets"]]
    admission=allocate(rows,workers=12);assert len(admission["admitted"])==12
    out.mkdir(parents=True,exist_ok=False);dump(out/"choices.json",decisions);dump(out/"schedule.json",admission)
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("matrix="+json.dumps({"include":[{"hero":x["shot"]} for x in admission["admitted"]]},separators=(",",":"))+"\n")
def spatial(hero,out,work):
    plate=stage(hero,work)
    preview=runpy.run_path("projects/american-empire/test2/preview.py")
    preview["analyze"](plate,ASSETS[hero],out)
def coverage(shot,s):
    must=required(shot);rows={}
    for key,item in inventory().items():
        if key in must:continue
        group,ident=key.split(":",1)
        if group=="specialist":
            reason={"flux-cpu":"source-conditioned editing only, not text-only regeneration","flux-edit-cpu":"source composition prioritized in this shot; separate candidates elsewhere","wan-cpu":"separate bounded motion candidate; not credited without accepted consumption","ltx-cpu":"no reviewed continuous-motion output; use source poses for editorial candidate","rife":"native 24fps; interpolation not required for still-derived picture","real-esrgan":"native source exceeds 1600x900 delivery resolution","qwen-tts":"dialogue is handled in separate sound stage","qwen-tts-1.7b":"Daniel dialogue is handled separately","fish-s2":"Claire dialogue handled separately","mmaudio":"continuity sound handled in private mix","mmaudio-44k":"continuity sound handled in private mix","ace-step":"original score remains authoritative","whisper-cpu":"locked caption timings are authoritative"}.get(ident,"not required by this shot")
        elif group=="fx":reason="Not in shot-specific approved effect recipe; avoid global changes to original drawing."
        elif group=="backend":reason="Native graphical Godot selected; no substitution."
        elif group=="media":reason="Not selected as independent shot input: "+str(item.get("requires","not applicable"))
        elif group=="workflow":reason="Not separately executed in shot; delivery and QC have film-level scope."
        elif group in {"model","planner"}:reason="Qwen planner and registered specialists separately accounted; no extra standalone model output selected."
        else:raise ValueError("unclassified "+group)
        rows[key]={"status":"excluded","reason":reason}
    return compile_plan(shot,direction=s["direction"],scope="locked_source_living_scene",dispositions=rows)
def render(hero,analysis,variant,choices,out,work):
    a=ASSETS[hero];s=next(x for x in PLAN["shots"] if x["hero"]==hero)
    plate=stage(hero,work/"original");e=json.loads((analysis/"analysis.json").read_text())
    assert e["source_sha256"]==a["sha256"]
    inputs=work/"bound";inputs.mkdir(parents=True,exist_ok=True)
    for src,name in [(plate,"source.png"),(plate,"clean.png"),(analysis/"depth.png","depth.png"),(analysis/"subject.png","subject.png"),(analysis/"analysis.json","analysis.json")]:shutil.copyfile(src,inputs/name)
    vr=None
    if a["flux"]:
        vr=json.loads((variant/"receipt.json").read_text())
        assert vr["source_sha256"]==a["sha256"] and sha256(variant/"edited.png")==vr["output_sha256"]
        edit=cv2.imread(str(variant/"edited.png"));orig=cv2.resize(cv2.imread(str(plate)),(768,432),interpolation=cv2.INTER_AREA)
        assert edit.shape==orig.shape and float(np.abs(edit.astype(np.float32)-orig).mean())<85,"candidate gross deviation"
        shutil.copyfile(variant/"edited.png",inputs/"variant.png")
    mask=cv2.resize(cv2.imread(str(inputs/"subject.png"),0),(W,H),interpolation=cv2.INTER_NEAREST)
    protect=cv2.GaussianBlur(cv2.dilate(mask,np.ones((23,23),np.uint8)).astype(np.float32)/255,(0,0),3)
    def rect(bounds):
        x0,y0,x1,y1=bounds;m=np.zeros((H,W),np.uint8)
        m[round(y0*H):round(y1*H),round(x0*W):round(x1*W)]=255
        return cv2.GaussianBlur(m.astype(np.float32)/255,(0,0),3)
    def save(name,m):assert cv2.imwrite(str(inputs/(name+".png")),np.uint8(np.clip(m,0,1)*255))
    win=np.maximum.reduce([rect(r) for r in a["windows"]])*(1-protect);save("window",win)
    lamp=rect([0,.12,.10,.60])*(1-protect);save("lamp",lamp)
    save("foreground",rect([0,.78,.30,1])*(1-protect))
    image=cv2.resize(cv2.imread(str(plate)),(W,H),interpolation=cv2.INTER_AREA).astype(np.float32)/255
    b,g,r=cv2.split(image)
    cyan=np.clip((np.minimum(b,g)-r-.025)*5,0,1)*np.clip((np.maximum(b,g)-.12)*3,0,1)
    device=np.zeros((H,W,3),np.float32)
    for idx,bounds in enumerate(a["devices"]):
        channel=2-(idx%3);device[:,:,channel]=np.maximum(device[:,:,channel],rect(bounds)*cyan*(1-protect))
    save("phone",device)
    records={p.stem:{"path":p.name,"sha256":sha256(p)} for p in inputs.iterdir() if p.is_file()}
    decision=json.loads(choices.read_text())[s["id"]]
    assert decision["request"]["options"]==choices_for(s)
    params={k:s[k] for k in ("zoom_from","zoom_to","cx0","cy0","cx1","cy1","move_begin","move_end","depth_shift")}
    params.update(fps=24,start=s["start"],duration=s["end"]-s["start"],shot_id=int(s["id"][1:]),hero=int(hero[1:]),system_mode=a["system"],**decision["parameters"])
    effects=["FX2-LIGHT-001"]
    regions={"FX2-LIGHT-001":{"roi":[0,.12,.10,.54],"strength":.22,"opacity":.13}}
    # City/window treatment only, no global atmosphere.
    if a["system"]==3:
        effects+=["FX2-ATM-001","FX2-SURFACE-023"]
        regions.update({"FX2-ATM-001":{"roi":[.68,.02,.98,.28],"strength":.26,"opacity":.18},"FX2-SURFACE-023":{"roi":[.71,.68,.98,.93],"strength":.24,"opacity":.15}})
    shot={"id":s["id"],"mode":"godot","scene":"projects/american-empire/godot/scene02_rev/stage.tscn","seconds":s["end"]-s["start"],"start_frame":round(s["start"]*24),"godot_inputs":records,"godot_parameters":params,"model_choice":decision,"fx_ids":effects,"fx_regions":regions}
    if vr:shot["reference_variant"]={"receipt":vr,"review":"environment_only","run_id":vr["run_id"]}
    cp=coverage(shot,s);data={"schema":SCHEMA,"fps":24,"width":W,"height":H,"shots":[shot],"scene_coverage":{s["id"]:cp}}
    out.mkdir(parents=True,exist_ok=True);sid=s["id"];dump(out/(sid+".manifest.json"),data)
    manifest_load(out/(sid+".manifest.json"),inputs)
    rec=render_one(data,shot,inputs,out)
    assert rec["frames"]==s["frames"] and rec["source_sha256"]==a["sha256"]
    assert rec["godot_pre_fx_moving_frames"]>0 and rec["video_sha256"]==sha256(out/(sid+".mp4"))
    verify_coverage(out/"PRODUCTION_EXECUTION_LEDGER.json",rec["scene_coverage"])
    dump(out/(sid+".receipt.json"),rec)
    print(json.dumps({"shot":sid,"frames":rec["frames"],"moving":rec["godot_pre_fx_moving_frames"],"capabilities":rec["scene_coverage"]["executed_and_consumed"]}))
def assemble(root,out):
    out.mkdir(parents=True,exist_ok=False);rows=[];lines=[]
    for s in PLAN["shots"]:
        folder=root/("ae-s2-cinema-"+s["hero"]);sid=s["id"];data=json.loads((folder/(sid+".manifest.json")).read_text());rec=json.loads((folder/(sid+".receipt.json")).read_text());movie=folder/(sid+".mp4")
        assert sha256(movie)==rec["video_sha256"] and rec["frames"]==s["frames"]
        assert reconcile(data["scene_coverage"][sid],data["shots"][0],rec)==rec["scene_coverage"]
        verify_coverage(folder/"PRODUCTION_EXECUTION_LEDGER.json",rec["scene_coverage"])
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_streams","-of","json",str(movie)]))["streams"][0]
        assert int(probe["nb_read_frames"])==s["frames"] and probe["r_frame_rate"]=="24/1" and [probe["width"],probe["height"]]==[W,H]
        lines.append("file '"+str(movie.resolve())+"'");rows.append(rec)
    assert sum(x["frames"] for x in rows)==2304
    cat=out/"concat.txt";cat.write_text("\n".join(lines)+"\n")
    movie=out/"AE_Scene02_CINEMATOGRAPHY_CANDIDATE.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",str(cat),"-c","copy","-movflags","+faststart",str(movie)],check=True)
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_streams","-of","json",str(movie)]))["streams"][0];assert int(probe["nb_read_frames"])==2304
    dump(out/"picture_receipt.json",{"schema":"godrender.new-scene-picture.v1","status":"technical_picture_pass_creative_review_pending","sha256":sha256(movie),"frames":2304,"width":W,"height":H,"fps":24,"inventory_count":len(inventory()),"shots":rows,"old_movie_frames_used":0,"action_limitation":"Camera/FX-only workprint; independently generated Claire motion must pass review before integration.","usage":"noncommercial_evaluation","human_approval":False})
    cat.unlink()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("command",choices=["stage","spatial","plan","render","assemble"]);p.add_argument("--hero");p.add_argument("--analysis",type=Path);p.add_argument("--variant",type=Path);p.add_argument("--choices",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--work",type=Path);p.add_argument("--root",type=Path)
    a=p.parse_args()
    if a.command=="stage":print(stage(a.hero,a.out))
    elif a.command=="spatial":spatial(a.hero,a.out,a.work)
    elif a.command=="plan":planning(a.out)
    elif a.command=="render":render(a.hero,a.analysis,a.variant,a.choices,a.out,a.work)
    else:assemble(a.root,a.out)
