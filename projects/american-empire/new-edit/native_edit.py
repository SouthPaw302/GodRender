"""New Scene 01 edit: no old footage. Bind exact originals, actual FLUX variants and spatial analysis.
Director-authored shot design, Qwen bounded FX profile choice, JEV inventory validation, mesh admission.
"""
import argparse,hashlib,json,os,runpy,shutil,subprocess
from pathlib import Path
import cv2,numpy as np
from general.reusable.tools.scene_planner import choice,compile_plan
from general.reusable.tools.scene_coverage import inventory,required,receipt as reconcile
from general.reusable.tools.mesh_scheduler import allocate
from general.reusable.tools.mesh_worker import measure
from render.godrender_runtime import render_one,SCHEMA,sha256,manifest_load
from general.reusable.tools.execution_ledger import verify_coverage
ROOT=Path("projects/american-empire")
PLAN=json.loads((ROOT/"test2/PLAN.json").read_text())
DIRECTOR=json.loads((ROOT/"new-edit/DIRECTOR_PLAN.json").read_text())
D={s["id"]:s for s in DIRECTOR["shots"]}
W,H=DIRECTOR["width"],DIRECTOR["height"]
def dump(path,data):Path(path).write_text(json.dumps(data,indent=2)+"\n")
def choices_for(s):
    outside=s["hero"]=="H01"
    return {"A":{"rain_strength":1.15 if outside else .92,"haze_strength":.78 if outside else .45,"variant_weight":.34,"reflection_strength":.78,"practical_strength":.7},
            "B":{"rain_strength":1.4 if outside else 1.10,"haze_strength":.95 if outside else .62,"variant_weight":.39,"reflection_strength":.95,"practical_strength":.8}}
def planning(out):
    from scripts.scene_model_choice import QwenChooser
    chooser=QwenChooser()
    decisions={s["id"]:choice(s["id"],s["direction"]+"; "+D[s["id"]]["treatment"],choices_for(s),chooser) for s in PLAN["shots"]}
    rows=[{"shot":a["id"],"id":"native-godot","provider":"godot","state":"ready","purpose":"required","model_bytes":None,"downstream_count":2} for a in PLAN["assets"]]
    schedule=allocate(rows,workers=6)
    assert len(schedule["admitted"])==6
    out.mkdir(parents=True,exist_ok=False);dump(out/"choices.json",decisions);dump(out/"schedule.json",schedule)
    matrix={"include":[{"hero":a["shot"]} for a in schedule["admitted"]]}
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("matrix="+json.dumps(matrix,separators=(",",":"))+"\n")
def coverage(shot,s):
    catalog=inventory();must=required(shot)
    rows={}
    # Intent-specific full inventory accounting, never select unsupported operations merely to inflate counts.
    for key,item in catalog.items():
        if key in must:continue
        group,ident=key.split(":",1)
        if group=="fx":
            reason=f"{item.get('name',ident)} not in authored {s['id']} effect recipe; preserve protected art and the script-motivated weather/light. Native shader handles rain, depth and reflections; only enumerated canonical post effects are selected."
        elif group=="specialist":
            why={"flux-cpu":"reference-conditioned FLUX selected instead of text regeneration","wan-cpu":"preserve illustrated face/anatomy; no reviewed continuous motion candidate","ltx-cpu":"preserve illustrated face/anatomy; no reviewed continuous motion candidate","rife":"Godot produces every frame at native 24fps","real-esrgan":"source is 1672x941, delivery 1600x900; no upscaling required","sam2":"exterior has no character to segment","qwen-tts":"retain verified existing dialogue stems","qwen-tts-1.7b":"retain verified existing dialogue stems","fish-s2":"retain verified existing dialogue stems","ace-step":"retain original score","whisper-cpu":"retain script-verified caption timing","mmaudio":"retain and remix existing environment stems","mmaudio-44k":"retain and remix existing environment stems"}.get(ident,"not required by shot's actual inputs")
            reason=why
        elif group=="model":reason="No independent local model result selected for this shot; registered specialist and Qwen planner identities counted separately."
        elif group=="planner":reason="Only the pinned Qwen scene planner selected."
        elif group=="backend":reason="New picture produced by graphical Godot; neither still_fx nor old video_fx is a substitute."
        elif group=="media":reason="Not selected as a separate executable capability for this recipe: "+str(item.get("requires","no applicable input"))+". Source texture, generated reference variation, native depth and native Godot are explicitly counted."
        elif group=="workflow":reason="Not independently selected as a shot execution backend: "+item.get("name",ident)+". Scene-specific source treatment is native Godot plus canonical FX; assembly, audio and temporal QC are separate film-stage operations."
        else:raise ValueError("unknown inventory group")
        rows[key]={"status":"excluded","reason":reason}
    return compile_plan(shot,direction=s["direction"],scope="locked_source_living_scene",dispositions=rows)
def render(hero,analysis,variant,choices,out,work):
    asset=next(a for a in PLAN["assets"] if a["id"]==hero)
    preview=runpy.run_path(str(ROOT/"test2/preview.py"))
    preview["prepare"](work/"plates",with_audio=False)
    plate=work/"plates"/asset["file"];assert sha256(plate)==asset["sha256"]
    e=json.loads((analysis/"analysis.json").read_text());assert e["source_sha256"]==asset["sha256"]
    vr=json.loads((variant/"receipt.json").read_text());assert vr["source_sha256"]==asset["sha256"] and sha256(variant/"edited.png")==vr["output_sha256"]==DIRECTOR["variant_review"]["variants"][hero]
    assert cv2.imread(str(variant/"edited.png")).shape[:2]==(432,768)
    inputs=work/"bound";inputs.mkdir(parents=True,exist_ok=True)
    for src,name in [(plate,"source.png"),(analysis/"depth.png","depth.png"),(analysis/"analysis.json","analysis.json"),(variant/"edited.png","variant.png")]:shutil.copyfile(src,inputs/name)
    if asset["subject_box"] is not None:shutil.copyfile(analysis/"subject.png",inputs/"subject.png")
    im=cv2.resize(cv2.imread(str(plate)),(W,H),interpolation=cv2.INTER_AREA)
    protect=np.zeros((H,W),np.float32)
    if (inputs/"subject.png").is_file():
        mask=cv2.resize(cv2.imread(str(inputs/"subject.png"),0),(W,H),interpolation=cv2.INTER_NEAREST)
        protect=cv2.GaussianBlur(cv2.dilate(mask,np.ones((23,23),np.uint8)).astype(np.float32)/255,(0,0),3)
    def rect(x0,y0,x1,y1):
        m=np.zeros((H,W),np.uint8);m[round(y0*H):round(y1*H),round(x0*W):round(x1*W)]=255
        return cv2.GaussianBlur(m.astype(np.float32)/255,(0,0),3)
    def save(name,mask):assert cv2.imwrite(str(inputs/(name+".png")),np.uint8(np.clip(mask,0,1)*255))
    bounds={"H01":[(0,0,1,1)],"H02":[(.55,.01,.675,.48),(.70,.01,.905,.48)],"H03":[(.535,.01,.66,.73),(.704,.01,.92,.73)],"H04":[(.65,.01,.97,.96)],"H05":[(.60,.01,.94,.90)],"H06":[(.532,.01,.70,.83),(.754,.01,.987,.97)]}
    window=np.maximum.reduce([rect(*r) for r in bounds[hero]])*(1-protect);save("window",window)
    lamp_bounds={"H01":(.03,.25,.25,.60),"H02":(0,.01,.20,.40),"H03":(0,.16,.12,.48),"H04":(.08,.22,.27,.64),"H05":(0,.20,.13,.60),"H06":(0,.19,.13,.55)}
    save("lamp",rect(*lamp_bounds[hero])*(1-protect))
    fg_bounds={"H01":(0,0,.36,1),"H02":(0,.72,.62,1),"H03":(0,.83,.34,1),"H04":(0,.02,.12,.92),"H05":(0,.80,.34,1),"H06":(0,.84,.27,1)}
    save("foreground",rect(*fg_bounds[hero])*(1-protect))
    if hero=="H02":save("phone",rect(.16,.67,.425,.845)*(1-protect))
    if hero=="H05":
        b,g,r=cv2.split(im);lum=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY);sky=rect(.57,.015,.92,.43)
        bright=((lum>177)&(b.astype(np.int16)>=r.astype(np.int16)-7)&(sky>.7)).astype(np.uint8)*255
        top=cv2.morphologyEx(lum,cv2.MORPH_TOPHAT,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(19,19)))
        bright[top<23]=0;bright=cv2.dilate(bright,np.ones((7,7),np.uint8))
        assert cv2.imwrite(str(inputs/"clean.png"),cv2.inpaint(im,bright,5,cv2.INPAINT_TELEA))
        save("bolt",cv2.GaussianBlur(bright.astype(np.float32)/255,(0,0),1.4))
    else:shutil.copyfile(plate,inputs/"clean.png")
    records={p.stem:{"path":p.name,"sha256":sha256(p)} for p in inputs.iterdir() if p.is_file()}
    out.mkdir(parents=True,exist_ok=True)
    all_choices=json.loads(choices.read_text())
    for s in PLAN["shots"]:
        if s["hero"]!=hero:continue
        sid=s["id"];i=int(sid[1:]);decision=all_choices[sid]
        assert decision["request"]["options"]==choices_for(s)
        params={k:v for k,v in D[sid].items() if k not in {"id","treatment"}}
        params.update(fps=24,start=s["start"],duration=s["end"]-s["start"],shot_id=i,hero=int(hero[1:]),**decision["parameters"])
        effects=[];regions={}
        if hero=="H01":
            effects=["FX2-ATM-001","FX2-SURFACE-023","FX2-LIGHT-028"]
            regions={"FX2-ATM-001":{"roi":[.33,.02,1,.5],"strength":.35,"opacity":.24},"FX2-SURFACE-023":{"roi":[.49,.68,.93,1],"strength":.42,"opacity":.24},"FX2-LIGHT-028":{"roi":[.02,.15,.29,.72],"strength":.25,"opacity":.20}}
        elif sid in {"S03","S04","S05","S06","S07","S08","S09","S10","S11"}:
            effects=["FX2-LIGHT-001"]
            # Screen-space practical region kept at extreme left; not on Claire.
            regions={"FX2-LIGHT-001":{"roi":[0,.04,.12,.54],"strength":.35,"opacity":.16}}
        shot={"id":sid,"mode":"godot","scene":"projects/american-empire/godot/stage.tscn","seconds":s["end"]-s["start"],"start_frame":s["start"]*24,"godot_inputs":records,"godot_parameters":params,"model_choice":decision,"reference_variant":{"receipt":vr,"review":"environment_only","run_id":48021213515},"fx_ids":effects,"fx_regions":regions}
        plan=coverage(shot,s)
        data={"schema":SCHEMA,"fps":24,"width":W,"height":H,"shots":[shot],"scene_coverage":{sid:plan}}
        dump(out/(sid+".manifest.json"),data)
        manifest_load(out/(sid+".manifest.json"),inputs)
        rec=render_one(data,shot,inputs,out)
        assert rec["frames"]==s["frames"] and rec["source_sha256"]==asset["sha256"]
        assert rec["godot_pre_fx_moving_frames"]>0 and rec["video_sha256"]==sha256(out/(sid+".mp4"))
        verify_coverage(out/"PRODUCTION_EXECUTION_LEDGER.json",rec["scene_coverage"])
        rec["variant_usage"]="noncommercial_evaluation"
        dump(out/(sid+".receipt.json"),rec)
        print(json.dumps({"shot":sid,"frames":rec["frames"],"moving":rec["godot_pre_fx_moving_frames"],"capabilities":rec["scene_coverage"]["executed_and_consumed"]}))
def assemble(root,out):
    out.mkdir(parents=True,exist_ok=False);rows=[];lines=[]
    for s in PLAN["shots"]:
        folder=root/("ae-new-edit-"+s["hero"]);sid=s["id"]
        data=json.loads((folder/(sid+".manifest.json")).read_text());rec=json.loads((folder/(sid+".receipt.json")).read_text());movie=folder/(sid+".mp4")
        assert sha256(movie)==rec["video_sha256"] and rec["frames"]==s["frames"]
        assert reconcile(data["scene_coverage"][sid],data["shots"][0],rec)==rec["scene_coverage"]
        verify_coverage(folder/"PRODUCTION_EXECUTION_LEDGER.json",rec["scene_coverage"])
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_streams","-of","json",str(movie)]))["streams"][0]
        assert int(probe["nb_read_frames"])==s["frames"] and probe["r_frame_rate"]=="24/1" and [probe["width"],probe["height"]]==[W,H]
        lines.append("file '"+str(movie.resolve())+"'");rows.append(rec)
    assert sum(r["frames"] for r in rows)==1920
    cat=out/"concat.txt";cat.write_text("\n".join(lines)+"\n")
    movie=out/"AE_Scene01_NEW_EDIT_PICTURE.mp4"
    subprocess.run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",str(cat),"-c","copy","-movflags","+faststart",str(movie)],check=True)
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_streams","-of","json",str(movie)]))["streams"][0];assert int(probe["nb_read_frames"])==1920
    dump(out/"picture_receipt.json",{"schema":"godrender.new-scene-picture.v1","status":"technical_picture_pass_creative_review_pending","sha256":sha256(movie),"frames":1920,"width":W,"height":H,"fps":24,"inventory_count":len(inventory()),"shots":rows,"old_movie_frames_used":0,"audio":"private original score and verified dialogue/foley to be mixed after download","usage":"noncommercial_evaluation","human_approval":False})
    cat.unlink()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("command",choices=["plan","render","assemble"]);p.add_argument("--hero");p.add_argument("--analysis",type=Path);p.add_argument("--variant",type=Path);p.add_argument("--choices",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--work",type=Path);p.add_argument("--root",type=Path)
    a=p.parse_args()
    if a.command=="plan":planning(a.out)
    elif a.command=="render":render(a.hero,a.analysis,a.variant,a.choices,a.out,a.work)
    else:assemble(a.root,a.out)
