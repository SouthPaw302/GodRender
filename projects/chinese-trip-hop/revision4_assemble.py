#!/usr/bin/env python3
"""Assemble exact R4 candidates using pinned native transition renderer, preserving the R3 timeline."""
import argparse,os,sys,json,zipfile,shutil,subprocess
from pathlib import Path
import numpy as np
from revision2_depth import boot_engine,load,dump,sha,PIN
from revision3_living_world import probe,pcm,run,RETURNS

def main(a):
    boot_engine(a)
    from render.film_transitions import transition_plan,render_picture
    from general.reusable.tools.export_variety_qc import analyze,compare_reports
    sel=load(a.selection);plan=load(a.plan/"LYRIC_EDIT_PASS_RECEIPT.json")
    baseline=load(a.previous/"REVISION3_QC_RECEIPT.json")
    pv=a.previous/"Remember_This_Song_Revision3_720p.mp4"
    assert sha(pv)==baseline["video_sha256"]==sel["parent_sha256"]
    prior={r["shot"]:r for r in load(a.previous/"CAMERA_DIRECTION_PASS_RECEIPT.json")["receipts"]}
    total=plan["frames"];assert total==6145 and len(plan["shots"])==42 and len(prior)==42
    a.out.mkdir(parents=True,exist_ok=True)
    heroes={}
    if a.heroes.is_file():
        assert a.heroes.stat().st_size==sel["hero_archive"]["size_bytes"] and sha(a.heroes)==sel["hero_archive"]["sha256"],"Hero archive differs from reviewed bytes"
        local=a.out/"hero-inputs";local.mkdir()
        expected=load(a.hero_manifest)
        with zipfile.ZipFile(a.heroes) as z:
            names=["HERO_STAGING_RECEIPT.json"]+[r["file"] for r in expected["shots"]]
            assert set(z.namelist())==set(names)
            for name in names:(local/name).write_bytes(z.read(name))
        actual=load(local/"HERO_STAGING_RECEIPT.json")
        for r in expected["shots"]:
            found=next(x for x in actual["shots"] if x["shot"]==r["shot"])
            for k in ("asset","file","sha256","frames","fps","start_frame"):assert found[k]==r[k],k
            p=local/r["file"];assert sha(p)==r["sha256"]
            streams=probe(p)["streams"];assert len(streams)==1 and streams[0]["codec_type"]=="video"
            v=streams[0];assert (int(v["nb_read_frames"]),v["width"],v["height"],v["avg_frame_rate"])==(r["frames"],1280,720,"24/1")
            heroes[r["shot"]]=(p,found)
    if a.require_heroes:assert set(heroes)=={"S018","S032"},"Both verified Gemini clips are required for full R4"
    chosen=[];clips=[];count=0
    for s in plan["shots"]:
        sid=s["id"];f=a.shards/f"rev3-world-{s['worker']}"/sid
        old=load(f/"CAMERA_DIRECTION_RECEIPT.json");p=f/(sid+".mp4")
        assert old==prior[sid] and old["run_id"] in (50003172249,50004322488) and old["engine_commit"]==PIN
        assert old["frames"]==s["frames"] and old["start_frame"]==s["start"]==count and sha(p)==old["video_sha256"]
        provider="R3 retained";receipt=old
        if sid in RETURNS:
            g=old["return_gif"];assert g["changed_frames"]>0 and sha(f/"return-motion.gif")==g["sha256"] and sha(f/"RETURN_GIF_LEDGER.json")==g["ledger_sha256"]
            assert sid not in sel["selected"] and sid not in heroes
        if sid in sel["selected"]:
            c=a.native/f"r4-native-{sid}";r=load(c/"NATIVE_SHOT_RECEIPT.json");p=c/(sid+".mp4")
            assert r["run_id"]==sel["godot_run"] and r["native_graphical"] and not r["events"] and r["engine_commit"]==PIN
            assert r["parent_video_sha256"]==old["video_sha256"] and r["source_sha256"]==old["source_sha256"]
            assert r["shot"]==sid and r["asset"]==s["asset_id"] and r["frames"]==s["frames"] and r["start_frame"]==s["start"]
            assert sha(p)==r["video_sha256"]==sel["selected"][sid]["sha256"]
            assert sha(c/"GODOT_CONSUMPTION.json")==r["scene_consumption_sha256"]
            provider="Godot native";receipt=r
        if sid in heroes:
            p,receipt=heroes[sid];assert receipt["asset"]==s["asset_id"] and receipt["frames"]==s["frames"] and receipt["start_frame"]==s["start"]
            provider="Gemini supplied"
        v=next(x for x in probe(p)["streams"] if x["codec_type"]=="video")
        assert int(v["nb_read_frames"])==s["frames"] and (v["width"],v["height"])==(1280,720) and v["avg_frame_rate"]=="24/1"
        clips.append((sid,p,s["frames"]));count+=s["frames"]
        chosen.append({"shot":sid,"asset":s["asset_id"],"frames":s["frames"],"start_frame":s["start"],"provider":provider,"sha256":sha(p),"receipt":receipt,"retained_return_gif":sid in RETURNS})
    assert count==total and sum(r["retained_return_gif"] for r in chosen)==13
    joins=transition_plan([{"id":"FX2-TRANS-032","joins":[{"shot_id":sid,"frames":16} for sid in ["S005","S009","S016","S024","S030"]]},{"id":"FX2-TRANS-031","joins":[{"shot_id":sid,"frames":20} for sid in ["S012","S022","S032","S039"]]}],[(sid,n) for sid,p,n in clips])
    pic=a.out/"picture.mp4"
    trans=render_picture(clips,joins,width=1280,height=720,fps=24,output=pic,seed=302,ledger=a.out/"TRANSITION_EXECUTION_LEDGER.json")
    assert int(probe(pic)["streams"][0]["nb_read_frames"])==total
    inv=load(a.source/"SOURCE_INVENTORY.json");audio=a.source/inv["audio"]["path"]
    assert sha(audio)==plan["source_sha256"]==baseline["audio_sha256"]
    full=len(heroes)==2
    final=a.out/("Remember_This_Song_R4_720p.mp4" if full else "Remember_This_Song_R4_NATIVE_PREVIEW_720p.mp4")
    target=total*2000
    run("ffmpeg","-v","error","-y","-i",str(pic),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-af",f"apad=whole_len={target},atrim=end_sample={target}","-ar","48000","-c:a","aac","-b:a","320k","-movflags","+faststart",str(final));pic.unlink()
    run("ffmpeg","-v","error","-xerror","-i",str(final),"-f","null","-")
    meta=probe(final);v=next(x for x in meta["streams"] if x["codec_type"]=="video");au=next(x for x in meta["streams"] if x["codec_type"]=="audio")
    assert int(v["nb_read_frames"])==total and abs(float(au["duration"])-total/24)<.05
    qc=subprocess.run(["ffmpeg","-hide_banner","-i",str(final),"-vf","blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-60dB:d=0.5","-an","-f","null","-"],capture_output=True,text=True,check=True)
    events=[x for x in qc.stderr.splitlines() if "black_start:" in x or "freeze_start:" in x or "freeze_end:" in x]
    (a.out/"BLACK_FREEZE_LOG.txt").write_text("\n".join(events)+"\n")
    x=np.frombuffer(pcm(audio),dtype=np.int16).astype(np.float32);y=np.frombuffer(pcm(final),dtype=np.int16).astype(np.float32);m=min(len(x),len(y));corr=float(np.corrcoef(x[:m],y[:m])[0,1])
    old=analyze(pv,5,.992,3,a.out/"R3_VARIETY.jpg");new=analyze(final,5,.992,3,a.out/"R4_VARIETY.jpg")
    dump(a.out/"R4_VARIETY_COMPARISON.json",compare_reports(old,new))
    report={"revision":4,"status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING" if not events and corr>.99 else "REVIEW_REQUIRED","full_R4_candidate":full,"missing_hero_shots":sorted(set(("S018","S032"))-set(heroes)),"file":final.name,"sha256":sha(final),"frames":total,"duration":total/24,"audio_sha256":sha(audio),"audio_waveform_correlation":corr,"av_delta_ms":abs(float(v["duration"])-float(au["duration"]))*1000,"black_freeze_events":events,"decoded_ok":True,"godot_shots":sorted(sel["selected"]),"gemini_shots":sorted(heroes),"retained_R3_shots":sum(r["provider"]=="R3 retained" for r in chosen),"return_gifs":13,"original_order_preserved":True,"parent_run":sel["parent_run"],"native_run":sel["godot_run"],"run_id":int(os.environ["GITHUB_RUN_ID"]),"lyric_alignment":"9/44 candidate only","creative_approval":False,"qualified_for_merge":False,"transitions":trans}
    dump(a.out/"R4_QC_RECEIPT.json",report);dump(a.out/"R4_SHOT_LINEAGE.json",chosen);dump(a.out/"ffprobe.json",meta)
    shutil.copy2(a.selection,a.out/"R4_SELECTION.json")
    for name in ("LYRIC_CANDIDATES_REVIEW_ONLY.srt","WHISPER_TRANSCRIPT.json","LYRIC_EDIT_PASS_RECEIPT.json"):shutil.copy2(a.plan/name,a.out/name)
    if heroes:shutil.rmtree(a.out/"hero-inputs")
    print("R4 FINAL QC",json.dumps({k:v for k,v in report.items() if k!="transitions"}),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("engine","plan","previous","source","shards","native","selection","hero-manifest","heroes","out"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--require-heroes",action="store_true");main(p.parse_args())
