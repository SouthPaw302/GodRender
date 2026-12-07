from common import *
import numpy as np,soundfile as sf,re
r={"status":"started","production_authority":"none","usage":"research/noncommercial only","engine_revision":os.environ["LLAMA_REVISION"],"device":"cpu","clips":[]}
def main():
    root=download("ggml-org/s2-pro-GGUF",["s2-pro-Q8_0.gguf","mmproj-s2-pro-BF16.gguf"],7_000_000_000,r)
    (OUT/"NOTICE.txt").write_text("This model is licensed under the Fish Audio Research License, Copyright © 39 AI, INC. Research/noncommercial evaluation only. See https://huggingface.co/fishaudio/s2-pro/blob/main/LICENSE.md . No model weights distributed.\n")
    cli=os.environ["FISH_CLI"]
    helptext=subprocess.check_output([cli,"--help"],stderr=subprocess.STDOUT,text=True)
    (OUT/"cli-help.txt").write_text(helptext)
    cases=[
      ("english-neutral","<|speaker:0|>The light is still burning. Someone must be out there."),
      ("english-whisper","<|speaker:0|>[whisper] The light is still burning. Someone must be out there."),
      ("spanish","<|speaker:0|>La luz sigue encendida. Debe de haber alguien allí."),
      ("dialogue","<|speaker:0|>Did you see the light? <|speaker:1|>Yes [laughing] we are not alone.")
    ]
    for name,prompt in cases:
        path=OUT/(name+".wav");tim=OUT/(name+"-time.txt")
        args=[cli,"-m",root/"s2-pro-Q8_0.gguf","-mm",root/"mmproj-s2-pro-BF16.gguf","-p",prompt,"-n","350","-t","4","-ngl","0","--seed","42","--output",path]
        r["status"]="synthesizing";save(r)
        start=time.monotonic()
        run(["/usr/bin/time","-v","-o",tim,*args])
        elapsed=time.monotonic()-start
        a,sr=sf.read(path,dtype="float32");dur=len(a)/sr
        rms=float(np.sqrt(np.mean(a*a)))
        if sr!=44100 or not np.isfinite(a).all() or not .5<=dur<=20 or rms<.001:raise RuntimeError("Invalid audio "+name)
        run(["ffmpeg","-v","error","-y","-i",path,"-codec:a","libmp3lame","-q:a","2",OUT/(name+".mp3")])
        m=re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)",tim.read_text())
        r["clips"].append({"name":name,"prompt":prompt,"duration_seconds":dur,"sample_rate":sr,"wall_seconds_including_load":elapsed,"real_time_factor":elapsed/dur,"peak_rss_kib":int(m[1]) if m else None,"rms":rms,"peak":float(np.max(np.abs(a))),"clipped_fraction":float(np.mean(np.abs(a)>=.99997)),"wav_sha256":sha(path)})
        save(r);print(json.dumps(r["clips"][-1],ensure_ascii=False),flush=True)
    r["status"]="technical_pass";save(r);print(json.dumps(r,ensure_ascii=False,indent=2))
if __name__=="__main__":guarded(r,main)
