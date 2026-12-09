"""Assemble original-settings dialogue; no image rendering or voice generation."""
import argparse, hashlib, json, subprocess, wave
from pathlib import Path
import numpy as np
from render.stem_mix import mix
ROOT=Path(__file__).resolve().parent
RATE=48000
def sha(p):return hashlib.file_digest(p.open("rb"),"sha256").hexdigest()
def ff(args):subprocess.run(["ffmpeg","-v","error","-xerror","-y",*map(str,args)],check=True,timeout=300)
def load(p,filters=None):
    cmd=["ffmpeg","-v","error","-xerror","-i",str(p)]
    if filters:cmd+=["-af",filters]
    return np.frombuffer(subprocess.check_output(cmd+["-f","f32le","-ac","2","-ar",str(RATE),"-"],timeout=180),dtype="<f4").reshape(-1,2).copy()
def write(p,x): 
    # Lossless floating point PCM, including the exact sample clock.
    subprocess.run(["ffmpeg","-v","error","-xerror","-y","-f","f32le","-ac","2","-ar",str(RATE),"-i","-","-c:a","pcm_f32le",str(p)],input=np.asarray(x,dtype="<f4").tobytes(),check=True,timeout=120)
def stamp(t):
    ms=round(t*1000);return f"{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}"
def main():
    p=argparse.ArgumentParser();p.add_argument("--sources",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    lock=json.loads((ROOT/"AUDIO_ASSEMBLY_LOCK.json").read_text()); cues=json.loads((ROOT/"DIALOGUE_REVISION.json").read_text())["dialogue"]
    assert len(cues)==len(lock["dialogue_sha256"])==15
    a.out.mkdir(parents=True,exist_ok=False);clips=a.out/"processed";clips.mkdir()
    bed=a.out/"silence.wav";write(bed,np.zeros((96*RATE,2),np.float32))
    rows=[];items=[];sub=[];previous_end=0
    for i,c in enumerate(cues):
        id=c["id"];speaker=c["speaker"];src=a.sources/speaker/(id+".wav");rec=json.loads(src.with_suffix(".json").read_text())
        source=lock["source_runs"][speaker]
        assert sha(src)==lock["dialogue_sha256"][id]==rec["sha256"]
        assert rec["run_id"]==source["run"] and rec["source_commit"]==source["commit"] and rec["text"]==c["text"] and rec["speaker"]==speaker
        # Preserve natural speech rate and original telephone/room EQ.
        eq="highpass=f=260,lowpass=f=3450" if speaker=="Daniel" else "highpass=f=85,lowpass=f=10000"
        x=load(src,eq);assert np.isfinite(x).all() and len(x)>0
        start=round(c["start"]*RATE);end=start+len(x)
        next_start=round(cues[i+1]["start"]*RATE) if i+1<len(cues) else 96*RATE
        assert start>=previous_end and end+round(.12*RATE)<=next_start, (id,"speech overlap")
        previous_end=end
        rms=float(np.sqrt(np.mean(x*x)));peak=float(np.max(np.abs(x)))
        assert rms>0.001 and peak>0
        gain=min(10**(-19.5/20)/rms,10**(-5/20)/peak)
        x*=gain
        dest=clips/(id+".wav");write(dest,x)
        row={"id":id,"speaker":speaker,"text":c["text"],"start":start/RATE,"end":end/RATE,"source_sha256":sha(src),"processed_sha256":sha(dest),"gain_db":20*np.log10(gain),"eq":eq,"tempo_factor":1.0}
        rows.append(row);items.append((dest,{"gain_db":0,"start_ms":round(c["start"]*1000)}))
        sub.append(f"{i+1}\n{stamp(row['start'])} --> {stamp(row['end'])}\n{c['text']}\n")
    peak=mix("ffmpeg",bed,items,96,a.out/"Dialogue.wav")
    bed.unlink()
    (a.out/"Dialogue.srt").write_text("\n".join(sub))
    (a.out/"dialogue_receipt.json").write_text(json.dumps({"status":"technical_dialogue_bus_pass_audition_pending","duration":96,"sample_rate":RATE,"channels":2,"peak_dbfs":peak,"picture_sha256":lock["picture_sha256"],"rows":rows,"dialogue_sha256":sha(a.out/"Dialogue.wav"),"subtitle_sha256":sha(a.out/"Dialogue.srt"),"creative_approval":False},indent=2)+"\n")
    # Compact listening reel: isolated dialogue with short natural pauses.
    reel=np.concatenate([v for f,_ in items for v in [load(f),np.zeros((RATE//2,2),np.float32)]])
    write(a.out/"Voice_Review.wav",reel)
if __name__=="__main__":main()
