"""Scene 02 deterministic stock editorial finish, using verified native Godot picture.
No rejected generated motion, no replacement master, no unsupported character-animation claims.
The public runner renders picture; the private audio owner can mux the exact locked streams.
"""
import argparse, hashlib, json, math, subprocess, tempfile
from pathlib import Path

P=Path("projects/american-empire-scene02-new-edit")
NATIVE_SHA="9c78e10792568e823ccaad1d827dffbb1b31e5bd633225b34f6c584d971f08af"
AUDIO_SHA="0c37b0e8b494528ba27ed34b13040e1c295cabcb952f8aa51e9e4619184372c4"
TOTAL=2304
W,H,FPS=1600,900,24

def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def run(*args):
    subprocess.run(list(map(str,args)),check=True)
def probe(p):
    x=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(p)]))
    v=next(s for s in x["streams"] if s["codec_type"]=="video")
    assert (int(v["nb_read_frames"]),v["r_frame_rate"],v["width"],v["height"])==(TOTAL,"24/1",W,H)
    return x
def packet_hash(p,stream):
    return subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-map",stream,"-c","copy","-f","hash","-hash","sha256","-"],text=True).strip()
def encode(src,out,vf,n,still=False):
    cmd=["ffmpeg","-hide_banner","-loglevel","error","-xerror","-y","-filter_threads","2"]
    if not still:cmd+=["-threads","2"]
    cmd+=["-i",str(src),"-an","-sn","-vf",vf,"-frames:v",str(n),"-c:v","libx264","-preset","fast","-crf","19","-pix_fmt","yuv420p","-threads","4","-r","24","-video_track_timescale","24000",str(out)]
    run(*cmd)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--native",type=Path,required=True);ap.add_argument("--out",type=Path,required=True);ap.add_argument("--audio-master",type=Path);a=ap.parse_args()
    plan=json.loads((P/"FINAL_STOCK_EDIT.json").read_text())
    manifest=json.loads((P/"EXTERNAL_STOCK_MOTION.json").read_text())
    refs={t["id"]:t for t in manifest["tasks"]}
    refs.update({t["id"]:t for t in plan["additional_sources"]})
    assert sha(a.native)==NATIVE_SHA
    probe(a.native)
    a.out.mkdir(parents=True,exist_ok=False)
    picture=a.out/"AE_Scene02_FINAL_STOCK_PICTURE.mp4"
    cursor=0;receipts=[]
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp);segments=[]
        def add(src,vf,n,still=False):
            dst=tmp/f"{len(segments):02}.mp4";encode(src,dst,vf,n,still)
            frames=subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_entries","stream=nb_read_frames","-of","csv=p=0",str(dst)],text=True)
            assert int(frames.strip())==n
            segments.append(dst)
        for row in plan["inserts"]:
            start,end=row["start"],row["end"];n=end-start
            assert cursor<=start<end<=TOTAL and n>=24
            if start>cursor:add(a.native,f"trim=start_frame={cursor}:end_frame={start},setpts=PTS-STARTPTS",start-cursor)
            ref=refs[row["id"]];src=Path(ref["source"])
            assert src.stat().st_size==ref["bytes"] and sha(src)==ref["sha256"]
            crop=row.get("crop","1672:940:0:0")
            # Subtle native camera move; no diffusion or false articulated movement.
            z=row.get("zoom",0.025)
            vf=(f"crop={crop},scale=3200:1800:flags=lanczos,"
                f"zoompan=z='1+{z}*on/{n-1}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={n}:s={W}x{H}:fps={FPS},setsar=1")
            add(src,vf,n,True)
            receipts.append({**row,"source_sha256":ref["sha256"],"frames":n,"method":"source-preserving editorial stock pose and bounded camera push"})
            cursor=end
        if cursor<TOTAL:add(a.native,f"trim=start_frame={cursor}:end_frame={TOTAL},setpts=PTS-STARTPTS",TOTAL-cursor)
        cat=tmp/"concat.txt";cat.write_text("\n".join("file '"+str(p)+"'" for p in segments)+"\n")
        run("ffmpeg","-v","error","-xerror","-y","-f","concat","-safe","0","-i",cat,"-c","copy","-movflags","+faststart",picture)
    probe(picture);run("ffmpeg","-v","error","-xerror","-i",picture,"-f","null","-")
    receipt={"status":"technical_picture_pass_creative_review_pending","native_run":48178365444,"native_sha256":NATIVE_SHA,"picture_sha256":sha(picture),"frames":TOTAL,"fps":FPS,"dimensions":[W,H],"duration":96,"inserts":receipts,"rejected_wan_used":False,"character_motion_limitation":"Pose edits and camera motion, not continuous articulated motion.","master_overwritten":False,"human_approval":False,"scene03":"hold"}
    if a.audio_master:
        assert sha(a.audio_master)==AUDIO_SHA
        final=a.out/"AE_Scene02_FINAL_REVIEW.mp4"
        run("ffmpeg","-v","error","-xerror","-y","-i",picture,"-i",a.audio_master,"-map","0:v:0","-map","1:a:0","-map","1:s:0","-c","copy","-movflags","+faststart",final)
        probe(final)
        for stream in ("0:a:0","0:s:0"):assert packet_hash(a.audio_master,stream)==packet_hash(final,stream)
        run("ffmpeg","-v","error","-xerror","-i",final,"-f","null","-")
        receipt.update(final_sha256=sha(final),audio_source_sha256=AUDIO_SHA,audio_packet_hash=packet_hash(final,"0:a:0"),subtitle_packet_hash=packet_hash(final,"0:s:0"),status="technical_av_pass_creative_review_pending")
    (a.out/"final_receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
if __name__=="__main__":main()
