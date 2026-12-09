"""Reference-conditioned CPU voice candidates; exact Episode 01 dry clips only."""
import argparse,hashlib,json,os
from pathlib import Path
import numpy as np
import soundfile as sf
import torch
import torchaudio
from huggingface_hub import snapshot_download
from qwen_tts import Qwen3TTSModel
from speechbrain.inference.speaker import SpeakerRecognition

ROOT=Path("projects/american-empire-scene02-new-edit")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,indent=2)+"\n")
def cosine(a,b):
    return float(torch.nn.functional.cosine_similarity(a.detach().float().flatten()[None,:],b.detach().float().flatten()[None,:]).item())
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--speaker",choices=["Claire","Daniel"],required=True)
    p.add_argument("--refs",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--phase",choices=["proof","generate"],required=True)
    p.add_argument("--proof",type=Path)
    a=p.parse_args()
    cfg=json.loads((ROOT/"VOICE_REFERENCE_PLAN.json").read_text())
    dialogue=json.loads((ROOT/"DIALOGUE_REVISION.json").read_text())["dialogue"]
    lock=json.loads((ROOT/"PICTURE_LOCK.json").read_text())
    assert lock["director_picture_accepted"] and not lock["director_audio_accepted"]
    torch.set_num_threads(4);torch.set_num_interop_threads(1)
    np.random.seed(cfg["seed"]);torch.manual_seed(cfg["seed"])
    refs={}
    for id,s in cfg["reference_clips"].items():
        d=a.refs/id;f=d/"stem.wav"
        assert sha(f)==s["sha256"],("source hash",id)
        rec=json.loads((d/"receipt.json").read_text())
        assert rec["run_id"]==cfg["source_run"] and rec["source_commit"]==cfg["source_commit"] and rec["outputs"]["stem.wav"]==s["sha256"]
        x,sr=sf.read(f,dtype="float32",always_2d=True)
        x=x.mean(axis=1)
        assert np.isfinite(x).all() and np.max(np.abs(x))>.01
        x=torchaudio.functional.resample(torch.from_numpy(x),sr,24000).numpy() if sr!=24000 else x
        refs[id]=x
    path=Path(snapshot_download(cfg["model"],revision=cfg["revision"],token=False,allow_patterns=["*.json","*.safetensors","*.txt","*.model","*.tiktoken"]))
    assert path.name==cfg["revision"],("model revision",str(path))
    model=Qwen3TTSModel.from_pretrained(str(path),device_map="cpu",dtype=torch.float32,attn_implementation="sdpa",local_files_only=True)
    def reference(name):
        c=cfg["characters"][name];ids=c["conditioning"]
        x=np.concatenate([v for i,id in enumerate(ids) for v in ([np.zeros(3600,dtype=np.float32),refs[id]] if i else [refs[id]])])
        return (x,24000)," ".join(cfg["reference_clips"][id]["text"] for id in ids)
    gate=cfg["technical_gate"]
    verifier_path=Path(snapshot_download(gate["verifier"],revision=gate["verifier_revision"],token=False,allow_patterns=["*.yaml","*.ckpt","*.txt"]))
    assert verifier_path.name.startswith(gate["verifier_revision"])
    verifier=SpeakerRecognition.from_hparams(source=str(verifier_path),savedir=os.path.join(os.environ["RUNNER_TEMP"],"ecapa-verifier"),overrides={"pretrained_path":str(verifier_path)},run_opts={"device":"cpu"})
    def embedding(audio):
        x,sr=audio
        signal=torch.as_tensor(x,dtype=torch.float32)
        if sr!=16000:signal=torchaudio.functional.resample(signal,sr,16000)
        with torch.inference_mode():
            return verifier.encode_batch(signal[None,:]).flatten()
    # Compare individual takes, not just concatenated reference embeddings.
    individual={id:embedding((x,24000)) for id,x in refs.items()}
    print(json.dumps({"verifier_revision":verifier_path.name,"original_pairwise_cosines":{i:{j:cosine(v,w) for j,w in individual.items()} for i,v in individual.items()}},indent=2))
    other="Daniel" if a.speaker=="Claire" else "Claire"
    ref,text=reference(a.speaker);otherref,_=reference(other)
    own=embedding(ref);opposite=embedding(otherref)
    hold=embedding((refs[cfg["characters"][a.speaker]["held_out"]],24000))
    baseline=cosine(own,hold);cross=cosine(own,opposite)
    gate=cfg["technical_gate"]
    held_cross=cosine(hold,opposite)
    a.out.mkdir(parents=True,exist_ok=False)
    calibration={"speaker":a.speaker,"verifier_revision":verifier_path.name,"original_heldout_cosine":baseline,"original_cross_cosine":cross,"heldout_other_cosine":held_cross,"pairwise":{i:{j:cosine(v,w) for j,w in individual.items()} for i,v in individual.items()}}
    save(a.out/"calibration.json",calibration)
    assert baseline>=gate["minimum_cosine"] and baseline-held_cross>=gate["minimum_cross_speaker_margin"],("original speaker separation failed",calibration)
    prompt=model.create_voice_clone_prompt(ref_audio=ref,ref_text=text,x_vector_only_mode=False)
    selected=[x for x in dialogue if x["speaker"]==a.speaker]
    if a.phase=="proof":
        selected=[x for x in selected if x["id"]==cfg["characters"][a.speaker]["proof"]]
    else:
        assert a.proof is not None
        proof=json.loads(a.proof.read_text())
        assert proof["speaker"]==a.speaker and proof["model_revision"]==cfg["revision"] and proof["source_commit"]==os.environ["GITHUB_SHA"] and proof["run_id"]==int(os.environ["GITHUB_RUN_ID"]) and proof["technical_pass"] is True and proof["verifier_revision"]==verifier_path.name
    rows=[]
    for cue in selected:
        torch.manual_seed(cfg["seed"])
        with torch.inference_mode():
            wavs,sr=model.generate_voice_clone(text=cue["text"],language="English",voice_clone_prompt=prompt,max_new_tokens=384)
        x=np.asarray(wavs[0],dtype=np.float32).reshape(-1)
        assert sr==24000 and np.isfinite(x).all() and .35<=len(x)/sr<=15 and np.max(np.abs(x))>.01
        v=embedding((x,sr));same=cosine(v,own);held=cosine(v,hold);different=cosine(v,opposite)
        passed=same>=gate["minimum_cosine"] and same-different>=gate["minimum_cross_speaker_margin"] and held>=gate["minimum_cosine"] and held-different>=gate["minimum_cross_speaker_margin"]
        f=a.out/(cue["id"]+".wav")
        sf.write(f,np.clip(x,-.98,.98),sr,subtype="PCM_16")
        rows.append({"id":cue["id"],"text":cue["text"],"sha256":sha(f),"seconds":len(x)/sr,"slot_seconds":cue["end"]-cue["start"],"needs_timing_review":len(x)/sr>cue["end"]-cue["start"],"own_cosine":same,"heldout_cosine":held,"other_cosine":different,"technical_pass":passed})
    receipt={"schema":"godrender.ae.voice-reference-receipt.v1","speaker":a.speaker,"phase":a.phase,"source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),"model":cfg["model"],"model_revision":cfg["revision"],"reference_source_run":cfg["source_run"],"reference_hashes":{i:cfg["reference_clips"][i]["sha256"] for i in cfg["characters"][a.speaker]["conditioning"]},"original_heldout_cosine":baseline,"original_cross_cosine":cross,"picture_sha256":lock["sha256"],"verifier_revision":verifier_path.name,"calibration":calibration,"technical_pass":all(r["technical_pass"] for r in rows),"creative_approval":False,"rows":rows}
    save(a.out/"receipt.json",receipt);print(json.dumps(receipt,indent=2))
    assert receipt["technical_pass"],"speaker similarity screen failed; do not use these candidates"
if __name__=="__main__":main()
