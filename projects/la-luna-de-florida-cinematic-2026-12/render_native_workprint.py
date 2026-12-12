"""Native GodRender picture workprint; explicit audio and review gates."""
import os,json,hashlib,subprocess,sys,zipfile,shutil
from pathlib import Path
from render.godrender_runtime import render_one
ROOT=Path.cwd()
PROJECT=ROOT/"projects/la-luna-de-florida-cinematic-2026-12"
MEDIA=PROJECT/"runner_media"
WORK=Path(os.environ["RUNNER_TEMP"])
M=json.loads((PROJECT/"NATIVE_WORKPRINT.json").read_text())
def sha(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def run(*args): subprocess.run(list(map(str,args)),check=True)
def stage():
    for name,p in M["packs"].items():
        out=MEDIA/name
        with out.open("wb") as w:
            for i in range(p["parts"]):
                with (MEDIA/"parts"/name/f"{i:02d}.bin").open("rb") as f: shutil.copyfileobj(f,w)
        assert sha(out)==p["sha256"], name
        if name.endswith(".zip"):
            with zipfile.ZipFile(out) as z:
                for member in z.namelist():
                    if member.startswith(name[:3]+"-S") and member.endswith(".png") and "/" not in member:
                        (MEDIA/member).write_bytes(z.read(member))
    for shot in M["shots"]:
        assert sha(MEDIA/shot["name"])==shot["sha256"], shot["id"]
def frames(p):
    return int(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_entries","stream=nb_read_frames","-of","csv=p=0",str(p)],text=True).strip())
def render(group):
    stage()
    out=WORK/"shard";out.mkdir(exist_ok=True)
    for index,x in enumerate(M["shots"]):
        if index//5!=group: continue
        original=MEDIA/x["name"];source=original
        video=source.suffix==".mp4"
        if video and x["source_start"]:
            source=MEDIA/(x["id"]+"-trim.mkv")
            run("ffmpeg","-v","error","-y","-ss",x["source_start"],"-i",original,"-map","0:v:0","-an","-frames:v",x["frames"],"-c:v","ffv1",source)
            assert frames(source)==x["frames"]
        rec={"id":x["id"],"mode":"video_fx" if video else "still_fx","seconds":x["frames"]/24,
             "video" if video else "image":{"path":source.relative_to(ROOT).as_posix(),"sha256":sha(source)},"fx_ids":[]}
        if video: rec["preserve_video_timing"]=True
        else:
            c=(1.015,1.055) if index%3==0 else (1.055,1.015) if index%3==1 else (1.025,1.045)
            rec["camera_move"]=[[c[0],.5,.5],[c[1],.5,.5]]
            if x["name"]=="sunrise.png":
                rec["fx_ids"]=["FX2-LIGHT-002"];rec["fx_regions"]={"FX2-LIGHT-002":{"roi":[.1,.02,.9,.47],"strength":.1,"opacity":.22}}
        receipt=render_one(M,rec,ROOT,out)
        src=out/receipt["video"];target=out/(x["id"]+".review.mp4")
        run("ffmpeg","-v","error","-y","-i",src,"-an","-c:v","libx264","-preset","veryfast","-crf","20","-threads","2","-pix_fmt","yuv420p",target)
        assert frames(target)==x["frames"]
        receipt.update(original_source_sha256=x["sha256"],source_start_seconds=x["source_start"],start_frame=x["start_frame"],end_frame_exclusive=x["end_frame_exclusive"],review_sha256=sha(target),review_frames=x["frames"])
        (out/(x["id"]+".receipt.json")).write_text(json.dumps(receipt,indent=2))
        src.unlink()
        print("NATIVE SHOT PASS",x["id"],x["frames"],receipt["fx_executed"],flush=True)
def assemble():
    out=WORK/"final";out.mkdir(exist_ok=True)
    shards=WORK/"shards"
    receipts=[];lines=[]
    for x in M["shots"]:
        folder=shards/f"la-luna-picture-shard-{(int(x['id'][1:])-1)//5}"
        clip=folder/(x["id"]+".review.mp4")
        rec=json.loads((folder/(x["id"]+".receipt.json")).read_text())
        assert sha(clip)==rec["review_sha256"] and rec["review_frames"]==x["frames"] and rec["original_source_sha256"]==x["sha256"]
        receipts.append(rec);lines.append("file '"+str(clip)+"'")
    listing=out/"concat.txt";listing.write_text("\n".join(lines)+"\n")
    picture=out/"La_Luna_Native_Picture.mp4"
    run("ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",listing,"-c","copy","-movflags","+faststart",picture)
    assert frames(picture)==M["frames"]
    run("ffmpeg","-v","error","-xerror","-i",picture,"-f","null","-")
    summary={"status":"TECHNICAL_PICTURE_RENDER_PASS_AUDIO_PENDING","picture_sha256":sha(picture),"frames":M["frames"],"shots":len(receipts),"creative_approval":False,"receipts":receipts}
    wav=WORK/"original.wav"
    if wav.exists() and sha(wav)==M["audio_sha256"]:
        master=out/"La_Luna_Native_Music_Workprint.mp4"
        run("ffmpeg","-v","error","-y","-i",picture,"-i",wav,"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","320k","-movflags","+faststart",master)
        assert frames(master)==M["frames"]
        run("ffmpeg","-v","error","-xerror","-i",master,"-f","null","-")
        summary.update(status="TECHNICAL_MUSIC_WORKPRINT_PASS_VISUAL_REVIEW_PENDING",master_sha256=sha(master),audio_sha256=sha(wav))
    (out/"RENDER_RECEIPT.json").write_text(json.dumps(summary,indent=2))
    print(summary["status"],M["frames"],len(receipts),flush=True)
if __name__=="__main__":
    if sys.argv[1]=="assemble": assemble()
    else: render(int(sys.argv[1]))
