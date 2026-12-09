"""Finish a verified repository-rendered Scene 02 picture with private locked sound.
Run outside public CI: no audio source or final AV bytes are committed to Git.
"""
import argparse, hashlib, json, subprocess
from pathlib import Path

SOURCE_SHA="0c37b0e8b494528ba27ed34b13040e1c295cabcb952f8aa51e9e4619184372c4"
AUDIO="SHA256=93edc044f860a087a140bb238b3011c967ff71567af54498c1a8248229cfbfdd"
SUBS="SHA256=a987c279e903d76126a3188a5b4d2c77cff84e47ada2875c59272b4233da6a9a"
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def packets(p,m):
    return subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-map",m,"-c","copy","-f","hash","-hash","sha256","-"],text=True).strip()
def main():
    p=argparse.ArgumentParser()
    for k in ("picture","receipt","audio-master","out"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--run-id",type=int,required=True);a=p.parse_args()
    rec=json.loads(a.receipt.read_text())
    assert rec["status"]=="technical_picture_pass_creative_review_pending" and rec["frames"]==2304 and rec["fps"]==24 and rec["dimensions"]==[1600,900]
    assert not rec["rejected_wan_used"] and not rec["master_overwritten"]
    assert sha(a.picture)==rec["picture_sha256"] and sha(a.audio_master)==SOURCE_SHA
    assert packets(a.audio_master,"0:a:0")==AUDIO and packets(a.audio_master,"0:s:0")==SUBS
    assert not a.out.exists()
    subprocess.run(["ffmpeg","-v","error","-xerror","-n","-i",str(a.picture),"-i",str(a.audio_master),"-map","0:v:0","-map","1:a:0","-map","1:s:0","-c","copy","-movflags","+faststart",str(a.out)],check=True)
    streams=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(a.out)]))["streams"]
    v=next(s for s in streams if s["codec_type"]=="video");au=next(s for s in streams if s["codec_type"]=="audio")
    assert (int(v["nb_read_frames"]),v["r_frame_rate"],v["width"],v["height"])==(2304,"24/1",1600,900)
    assert abs(float(v["duration"])-96)<0.001 and abs(float(au["duration"])-96)<0.05
    assert packets(a.out,"0:a:0")==AUDIO and packets(a.out,"0:s:0")==SUBS and packets(a.out,"0:v:0")==packets(a.picture,"0:v:0")
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(a.out),"-f","null","-"],check=True)
    rec.update(status="technical_av_pass_creative_review_pending",render_run=a.run_id,final_sha256=sha(a.out),final_bytes=a.out.stat().st_size,audio_source_sha256=SOURCE_SHA,audio_packet_hash=AUDIO,subtitle_packet_hash=SUBS,video_packets_preserved=True,full_decode_pass=True)
    a.out.with_suffix(".receipt.json").write_text(json.dumps(rec,indent=2)+"\n")
if __name__=="__main__":main()
