from common import *
import re,unicodedata,math
from faster_whisper import WhisperModel
r={"status":"started","production_authority":"none","device":"cpu","compute_type":"int8","clips":[]}
def words(t):
    # Preserve accented letters; ignore punctuation and case only.
    return re.findall(r"[^\W_]+",unicodedata.normalize("NFC",t).casefold(),flags=re.UNICODE)
def edits(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        nxt=[i]
        for j,y in enumerate(b,1):nxt.append(min(row[j]+1,nxt[-1]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]
def stamp(t):
    ms=max(0,round(t*1000));h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"
def main():
    source=Path("tts-input");receipt=json.loads((source/"receipt.json").read_text())
    assert receipt["status"]=="technical_pass" and len(receipt["clips"])==4
    from huggingface_hub import HfApi
    repo="cstr/whisper-large-v3-turbo-int8_float32"
    info=HfApi().model_info(repo,files_metadata=True,token=False)
    names=[x.rfilename for x in info.siblings if x.rfilename in {"model.bin","config.json","tokenizer.json","preprocessor_config.json","vocabulary.json","vocabulary.txt"}]
    if not {"model.bin","config.json","tokenizer.json"}.issubset(names):raise RuntimeError("Missing offline model data")
    root,m=model_files(repo,names,2_000_000_000);r.update(m);save(r)
    start=time.monotonic()
    model=WhisperModel(str(root),device="cpu",compute_type="int8",cpu_threads=4,num_workers=1,local_files_only=True)
    r["load_seconds"]=time.monotonic()-start
    for c in receipt["clips"]:
        name=c["name"];path=source/(name+".wav")
        if sha(path)!=c["wav_sha256"]:raise RuntimeError("Source hash mismatch")
        start=time.monotonic()
        segs,info=model.transcribe(str(path),beam_size=5,word_timestamps=True,vad_filter=False,condition_on_previous_text=False,task="transcribe")
        segs=list(segs);dt=time.monotonic()-start
        hypothesis=" ".join(s.text.strip() for s in segs)
        ref=words(c["text"]);hyp=words(hypothesis);n=edits(ref,hyp)
        if not segs or not hyp:raise RuntimeError("Empty transcription")
        records=[];srt=[]
        prev=0.
        for i,s in enumerate(segs,1):
            if not 0<=s.start<=s.end<=info.duration+.25 or s.start<prev-.05:raise RuntimeError("Invalid segment timing")
            prev=s.end
            records.append({"start":s.start,"end":s.end,"text":s.text,"words":[{"word":w.word,"start":w.start,"end":w.end,"probability":w.probability} for w in s.words or []]})
            srt.append(f"{i}\n{stamp(s.start)} --> {stamp(s.end)}\n{s.text.strip()}\n")
        (OUT/(name+".srt")).write_text("\n".join(srt),encoding="utf-8")
        (OUT/(name+".json")).write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf-8")
        r["clips"].append({"name":name,"expected_language":c["language"],"detected_language":info.language,"reference":c["text"],"hypothesis":hypothesis,"reference_words":len(ref),"word_errors":n,"wer":n/len(ref),"audio_seconds":info.duration,"inference_seconds":dt,"real_time_factor":dt/info.duration,"word_timestamp_count":sum(len(s["words"]) for s in records),"source_sha256":sha(path)})
        save(r);print(json.dumps(r["clips"][-1],ensure_ascii=False),flush=True)
    r["aggregate_wer"]=sum(c["word_errors"] for c in r["clips"])/sum(c["reference_words"] for c in r["clips"])
    r["language_matches"]=sum(c["detected_language"]=={"English":"en","Spanish":"es"}[c["expected_language"]] for c in r["clips"])
    r["quality_gate"]="pass" if r["aggregate_wer"]<=.25 and r["language_matches"]==4 else "review"
    r["status"]="technical_pass";save(r);print(json.dumps(r,ensure_ascii=False,indent=2))
if __name__=="__main__":guarded(r,main)
