#!/usr/bin/env python3
"""Assembly-only recovery from immutable run 49982462095; no shot re-render."""
from full_workprint import *
def finish(a):
    from render.godrender_runtime import manifest_load,verify_shard
    from render.film_transitions import transition_plan,render_picture
    from general.reusable.tools.scene_coverage import receipt as coverage_receipt
    d=manifest_load(a.source/"manifest.json",a.source);di=load(a.source/"direction.json")
    a.out.mkdir(parents=True,exist_ok=True);clips=[];receipts=[];gifs=[]
    for i,shot in enumerate(d["shots"]):
        sid=shot["id"];parent=a.shards/f"chinese-full-shards-{i%20}";folder=parent/sid
        base=folder/(sid+".mp4");r=load(folder/(sid+".receipt.json"));verify_shard(d,shot,r,base,PIN)
        assert r["scene_coverage"]==coverage_receipt(d["scene_coverage"][sid],shot,r)
        final=base
        if sid in di["gif_plan"]:
            g=load(folder/"gif_receipt.json");final=folder/(sid+"_gif.mp4")
            assert g["base_sha256"]==r["video_sha256"] and g["output_sha256"]==sha(final) and g["changed_frames"]>0 and g["frames"]==r["frames"]
            assert sha(parent/"gif"/g["gif_file"])==g["gif_sha256"] and sha(parent/"gif"/g["ledger_file"])==g["ledger_sha256"]
            gifs.append({"shot":sid,**g})
        clips.append((sid,final,r["frames"]));receipts.append(r)
    # Preserve original shot receipts; shorten only the late sequence to the actual decoded audio clock.
    audio=a.source/d["audio"]["path"];assert sha(audio)==d["audio"]["sha256"]
    pcm=a.out/"original_decoded.pcm"
    run("ffmpeg","-v","error","-xerror","-y","-i",str(audio),"-map","0:a:0","-ac","2","-ar","48000","-f","s16le",str(pcm))
    assert pcm.stat().st_size%4==0
    samples=pcm.stat().st_size//4;pcm.unlink()
    actual_frames=round(samples*FPS/48000)
    assert actual_frames>0 and abs(actual_frames*48000/FPS-samples)<=1000
    planned_frames=sum(n for _,_,n in clips)
    assert planned_frames==di["frames"]
    # Retain the complete opening and all source shots, including the final image.
    # Reduce a bounded late portion proportionally, with every clip at least 2.5 seconds.
    target_tail=10
    while target_tail<len(clips):
        prefix=sum(n for _,_,n in clips[:-target_tail])
        if actual_frames-prefix>=target_tail*60:break
        target_tail+=1
    prefix=sum(n for _,_,n in clips[:-target_tail]);tail=clips[-target_tail:]
    available=actual_frames-prefix;original_tail=sum(n for _,_,n in tail)
    assert 60*target_tail<=available<=original_tail
    extra=available-60*target_tail;weights=[n-60 for _,_,n in tail];den=sum(weights)
    assert den>0
    ideal=[extra*w/den for w in weights];lengths=[60+int(x) for x in ideal]
    for i in sorted(range(target_tail),key=lambda j:ideal[j]-int(ideal[j]),reverse=True)[:available-sum(lengths)]:lengths[i]+=1
    assert all(60<=m<=n for m,(_,_,n) in zip(lengths,tail))
    revised=clips[:-target_tail]+[(sid,p,m) for (sid,p,n),m in zip(tail,lengths)]
    assert sum(n for _,_,n in revised)==actual_frames and len(revised)==len(clips)
    adjustments=[{"shot":sid,"original_frames":old,"retained_frames":new} for (sid,_,old),(_,_,new) in zip(clips,revised) if old!=new]
    clips=revised
    timing={"source_header_duration":di["duration_seconds"],"decoded_samples_48k":samples,"decoded_duration_seconds":samples/48000,"original_planned_frames":planned_frames,"actual_frames":actual_frames,"late_shot_adjustments":adjustments,"audio_rounding_samples":int(actual_frames*48000/FPS)-samples}
    dump(a.out/"TIMING_RECOVERY.json",timing)
    print("DECODED CLOCK",json.dumps(timing),flush=True)
    joins=transition_plan(d["transitions"],[(sid,n) for sid,_,n in clips])
    picture=a.out/"picture.mp4"
    executed=render_picture(clips,joins,width=W,height=H,fps=FPS,output=picture,seed=302,ledger=a.out/"TRANSITION_EXECUTION_LEDGER.json")
    final=a.out/"Remember_This_Song_Workprint_720p.mp4";audio=a.source/d["audio"]["path"]
    assert sha(audio)==d["audio"]["sha256"]
    picture_probe=probe(picture);assert int(next(s for s in picture_probe["streams"] if s["codec_type"]=="video")["nb_read_frames"])==actual_frames
    target_samples=int(actual_frames*48000/FPS)
    run("ffmpeg","-v","error","-y","-i",str(picture),"-i",str(audio),"-map","0:v:0","-map","1:a:0","-c:v","copy","-af",f"apad=whole_len={target_samples},atrim=end_sample={target_samples}","-ar","48000","-c:a","aac","-b:a","320k","-movflags","+faststart",str(final))
    run("ffmpeg","-v","error","-xerror","-i",str(final),"-f","null","-")
    p=probe(final);v=next(s for s in p["streams"] if s["codec_type"]=="video");au=next(s for s in p["streams"] if s["codec_type"]=="audio")
    dump(a.out/"ffprobe.json",p)
    print("FINAL STREAM CLOCK",v.get("nb_read_frames"),v.get("duration"),au.get("duration"),flush=True)
    assert int(v["nb_read_frames"])==actual_frames and abs(float(au["duration"])-actual_frames/FPS)<.05
    # Technical QC only; no artistic approval.
    dump(a.out/"FULL_WORKPRINT_RECEIPT.json",{"status":"TECHNICAL_FULL_WORKPRINT_PASS_VISUAL_REVIEW_PENDING","runtime_commit":PIN,"file":final.name,"sha256":sha(final),"frames":actual_frames,"seconds":actual_frames/FPS,"timing_recovery":timing,"original_audio_sha256":sha(audio),"shot_count":len(clips),"gif_count":len(gifs),"transitions":executed,"native_shots":receipts,"gif_receipts":gifs,"human_visual_approval":False,"production_complete":False,"lyric_timing":di["lyric_timing"]})
    dump(a.out/"ffprobe.json",p);shutil.copy2(a.source/"direction.json",a.out/"direction.json");picture.unlink()
    run("ffmpeg","-v","error","-y","-i",str(final),"-vf","fps=1/10,scale=320:180,tile=5x6","-frames:v","1",str(a.out/"contact-sheet.jpg"))
    print("FULL WORKPRINT PASS",len(clips),actual_frames,len(gifs),len(executed),sha(final))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--engine",type=Path,required=True);p.add_argument("--source",type=Path,required=True);p.add_argument("--shards",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();exact_engine(a.engine);finish(a)
