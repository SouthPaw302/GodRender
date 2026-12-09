"""Private final mix/mux, never commit or publish private soundtrack bytes."""
import argparse, hashlib, json, subprocess, zipfile, sys
from pathlib import Path
import numpy as np
from render.stem_mix import mix
sys.path.insert(0,str(Path(__file__).resolve().parent))
from assemble_dialogue_bus import load, write, sha, ff, RATE
ROOT=Path(__file__).resolve().parent
def packets(p,m):
    return subprocess.check_output(["ffmpeg","-v","error","-i",str(p),"-map",m,"-c","copy","-f","hash","-hash","sha256","-"],text=True,timeout=180).strip()
def main():
    p=argparse.ArgumentParser()
    for k in ("picture","score","archive","dialogue","out"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();lock=json.loads((ROOT/"AUDIO_ASSEMBLY_LOCK.json").read_text())
    assert sha(a.picture)==lock["picture_sha256"] and sha(a.score)==lock["score_sha256"] and sha(a.archive)==lock["archive_sha256"]
    r=json.loads((a.dialogue/"dialogue_receipt.json").read_text())
    assert r["status"]=="technical_dialogue_bus_pass_audition_pending" and r["picture_sha256"]==lock["picture_sha256"] and len(r["rows"])==15
    assert sha(a.dialogue/"Dialogue.wav")==r["dialogue_sha256"] and sha(a.dialogue/"Dialogue.srt")==r["subtitle_sha256"]
    a.out.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(a.archive) as z:
        for name,h in lock["fx_sha256"].items():
            matches=[x for x in z.namelist() if Path(x).name==name];assert len(matches)==1
            dest=a.out/name;dest.write_bytes(z.read(matches[0]));assert sha(dest)==h
    n=96*RATE;t=np.arange(n)/RATE
    score=load(a.score);assert len(score)>=n;score=score[:n]
    # Preserve prior dramatic silence, extend ducking to added dialogue.
    db=np.interp(t,[0,56.55,57,67.5,68,69.65,69.95,70.95,71.7,72.1,72.65,73,76.4,77,85.4,85.8,88,88.6,96],[0,0,-6,-6,-8,-8,-26,-26,-2,0,0,-6,-6,0,0,-7,-7,0,0])
    for c in r["rows"]:
        duck=np.interp(t,[0,max(.001,c["start"]-.35),c["start"],c["end"],min(96,c["end"]+.6),96],[0,0,-6,-6,0,0])
        db=np.minimum(db,duck)
    score*=np.power(10,db[:,None]/20)
    write(a.out/"Score_Ducked.wav",score)
    stems=[a.out/"Rain_Ambience.wav",a.out/"Sound_Effects.wav",a.dialogue/"Dialogue.wav"]
    tracks=[score]+[load(x) for x in stems];assert all(len(x)==n for x in tracks)
    combined=sum(tracks);peak=float(np.max(np.abs(combined)));assert np.isfinite(peak) and peak>0
    gain=min(1,10**(-2/20)/peak)
    # One common headroom gain; source files are not altered.
    bed=a.out/"Score_Mix_Input.wav";write(bed,score*gain)
    items=[(x,{"gain_db":20*np.log10(gain),"start_ms":0}) for x in stems]
    mix_peak=mix("ffmpeg",bed,items,96,a.out/"Master_Mix.wav")
    movie=a.out/"AE_Scene02_DIALOGUE_REVIEW.mp4"
    ff(["-i",a.picture,"-i",a.out/"Master_Mix.wav","-i",a.dialogue/"Dialogue.srt","-map","0:v:0","-map","1:a:0","-map","2:s:0","-c:v","copy","-c:a","aac","-b:a","320k","-c:s","mov_text","-metadata:s:s:0","language=eng","-movflags","+faststart",movie])
    assert packets(movie,"0:v:0")==packets(a.picture,"0:v:0")
    streams=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(movie)]))["streams"]
    v=next(s for s in streams if s["codec_type"]=="video");au=next(s for s in streams if s["codec_type"]=="audio")
    assert (int(v["nb_frames"]),v["r_frame_rate"],v["width"],v["height"])==(2304,"24/1",1600,900)
    assert abs(float(v["duration"])-96)<.001 and abs(float(au["duration"])-96)<.05
    subprocess.run(["ffmpeg","-v","error","-xerror","-threads","4","-i",str(movie),"-map","0:v:0","-map","0:a:0","-f","null","-"],check=True,timeout=300)
    assert np.max(np.abs(load(movie)))<1
    (a.out/"FINAL_RECEIPT.json").write_text(json.dumps({"status":"technical_av_pass_creative_review_pending","picture_sha256":sha(a.picture),"score_sha256":sha(a.score),"archive_sha256":sha(a.archive),"dialogue_sha256":r["dialogue_sha256"],"video_packet_sha256":packets(movie,"0:v:0"),"video_packets_preserved":True,"full_decode_pass":True,"duration":96,"frames":2304,"mix_peak_dbfs":mix_peak,"common_gain_db":20*np.log10(gain),"final_sha256":sha(movie),"creative_approval":False},indent=2)+"\n")
if __name__=="__main__":main()
