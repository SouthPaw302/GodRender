"""Isolated FX recovery execution. No production approval or registry mutation.
Real inputs require --source and --second for transitions, --depth for depth
routes, --audio for reactive routes, and --mask for 2.5D. Fixture mode is
explicit and never accepted as production media.
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, subprocess
from dataclasses import asdict
from importlib import import_module
from pathlib import Path
import cv2
import numpy as np
from .runtime import FXContext, FXRuntime
from . import living_still_fx as living
from . import material_reactive_layers as materials
from .matched_angle_viewpoint import matched_angle_viewpoint
from .threshold_prism_bleed import apply_threshold_prism_bleed, ThresholdPrismParams
HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "registry.json"
CATALOG = HERE / "recovery_catalog.json"
def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def obj(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))
def save(p,x):
    Path(p).write_text(json.dumps(x,indent=2,sort_keys=True)+"\n")
def mod(path):
    return import_module("general.reusable."+path)
def entries():
    cat=obj(CATALOG); reg=obj(REGISTRY)["effects"]
    for x in cat["effects"]:
        assert reg[x["id"]]["name"]==x["name"]
    return {x["id"]:dict(x,current_gate=reg[x["id"]]["gate_status"]) for x in cat["effects"]}
def fixture(w=320,h=180):
    yy,xx=np.mgrid[:h,:w].astype(np.float32);a=np.stack([50+80*yy/h+15*np.sin(xx/8),55+60*xx/w+8*np.cos(yy/7),62+85*yy/h],-1)
    a=np.uint8(np.clip(a,0,255));b=np.flip(a,1).copy()
    cv2.rectangle(a,(45,30),(105,156),(44,75,112),-1)
    cv2.rectangle(a,(55,46),(94,104),(170,202,236),-1)
    cv2.circle(a,(240,36),14,(190,218,244),-1)
    cv2.line(a,(0,115),(w-1,115),(120,145,160),2)
    cv2.rectangle(b,(200,50),(270,155),(90,138,168),-1)
    cv2.circle(b,(74,42),18,(190,218,244),-1)
    depth=np.clip(yy/h+.12*np.sin(xx/w*math.pi*2),0,1).astype(np.float32)
    mask=np.zeros((h,w),np.uint8);cv2.ellipse(mask,(76,108),(21,44),0,0,360,255,-1)
    t=np.arange(48000*3,dtype=np.float32)/48000
    audio=(.25*np.sin(t*math.tau*110)*(.6+.4*np.sin(t*math.tau*1.5))+.12*np.sin(t*math.tau*1300)*(t>1)).astype(np.float32)
    return a,b,depth,mask,audio,48000
def image(p):
    a=cv2.imread(str(p),cv2.IMREAD_COLOR)
    if a is None:
        raise ValueError("Unreadable source image")
    return a
def depth_map(p,shape):
    a=cv2.imread(str(p),cv2.IMREAD_UNCHANGED)
    if a is None or a.ndim!=2 or a.dtype not in (np.uint8,np.uint16):raise ValueError("Depth must be grayscale 8/16 bit")
    return cv2.resize(a,shape).astype(np.float32)/np.iinfo(a.dtype).max
def load_inputs(args):
    if args.fixture:
        if any((args.source,args.second,args.depth,args.mask,args.audio)):
            raise ValueError("Fixture and real input modes are mutually exclusive")
        return (*fixture(),{"fixture":True,"depth":"synthetic_fixture_not_model_depth","audio":"synthetic_fixture"})
    if not args.source:raise ValueError("Provide real --source or explicit --fixture")
    a=image(args.source);h,w=a.shape[:2]
    if w>1920 or h>1080 or w%2 or h%2:raise ValueError("Use even dimensions <=1920x1080")
    b=image(args.second) if args.second else None
    if b is not None and b.shape!=a.shape:raise ValueError("Second plate must match source dimensions")
    d=depth_map(args.depth,(w,h)) if args.depth else None
    mask=cv2.imread(str(args.mask),0) if args.mask else None
    if args.mask and (mask is None or mask.shape!=(h,w) or not np.any(mask)):raise ValueError("Mask must be source-aligned and nonempty")
    audio,sr=None,None
    if args.audio:audio,sr=mod("generative-engine.audio.reactive_core").load_audio(args.audio)
    return a,b,d,mask,audio,sr,{"fixture":False,"inputs":{k:sha(v) for k,v in (("source",args.source),("second",args.second),("depth",args.depth),("mask",args.mask),("audio",args.audio)) if v}}
def delta(a,b):return float(np.mean(cv2.absdiff(a,b)))
def renderer(eid,a,b,d,mask,controls,n,fps):
    """Explicit native callable adapters; never route unapproved FX through production executor."""
    info=entries()[eid];kind=info["route"]
    if info["gate"]!="proof_required" or not kind:raise ValueError("Not an executable recovery effect")
    h,w=a.shape[:2];rt=FXRuntime(seed=302)
    painter=mod("painterly-motion.hybrid_painterly_fx")
    ext=mod("painterly-motion.video_fx.painterly_motion_extensions")
    meta={"route":kind}
    need_depth=eid in {"FX2-MOTION-001","FX2-MOTION-004","FX2-SPATIAL-001","FX2-SPATIAL-004"}
    if need_depth and d is None:raise ValueError("Source-aligned --depth required")
    if kind=="transition" and b is None:raise ValueError("--second required for transition")
    if eid in {"FX2-FIRE-003","FX2-SURFACE-002","FX2-VIS-001","FX2-AUDIO-001"} and not controls:
        raise ValueError("Measured --audio controls required")
    if kind=="layered_25d":
        if mask is None:raise ValueError("Source-aligned --mask required")
        ops=mod("depth-parallax-25d.depth_parallax_25d")
        binary=np.uint8(mask>=128)*255;alpha=ops.signed_distance_alpha(binary,3)
        bg=ops.inpaint_background(a,binary)
    if kind=="learned_atmosphere":
        nerf=mod("painterly-motion.video_fx.tiny_nerf_volume")
        net,training=nerf.train_family("dawn",samples=4000,steps=75);meta["training"]=training
        meta["claim"]="Learned synthetic atmospheric field, not scene reconstruction"
    if kind=="depth_warp":parallax=mod("generative-engine.spatial.living_parallax")
    if kind=="visualizer":vis=mod("generative-engine.visualizers.reactive_field")
    def f(i):
        p=i/max(1,n-1);t=i/fps
        c=controls[min(i,len(controls)-1)] if controls else {"time":t,"rms_n":0.0,"onset_n":0.0}
        ctx=FXContext(t=t,duration=n/fps,frame_index=i,fps=fps,energy=float(c["rms_n"]),transient=float(c["onset_n"]))
        if eid in {"FX2-ATM-003","FX2-LIGHT-004"}:return rt.apply(a,{"id":eid,"strength":.45},ctx)
        if eid in {"FX2-ATM-005","FX2-ATM-006","FX2-ATM-007","FX2-ATM-008","FX2-LIGHT-005","FX2-LIGHT-006","FX2-MOTION-005","FX2-SURFACE-003"}:
            return getattr(living,info["name"])(a,ctx)
        if eid=="FX2-LIGHT-003":return ext.localized_specular_glint(a,p,center=(.5,.4))
        if eid=="FX2-FIRE-003":return materials.orbital_embers(a,ctx)
        if eid=="FX2-SURFACE-002":return materials.reactive_material_split(a,ctx,strength=.5)
        if eid=="FX2-MOTION-001":return painter.depth_parallax(a,d,p,amount=5.)
        if eid=="FX2-MOTION-004":return ext.depth_focus_breath(a,d,p,amount=1.2)
        if eid=="FX2-CAMERA-025":return matched_angle_viewpoint(a,yaw_deg=.65*math.sin(math.tau*p),overscan=1.04,focal_px=max(w,h)*1.4)
        if kind=="transition":
            if eid=="FX2-TRANS-006":return living.crossfade_dissolve(a,b,p)
            raw = getattr(rt,info["implementation"]["method"])(a,b,p)
            if eid in {"FX2-TRANS-002", "FX2-TRANS-004"}:
                # Original local mask is an accent, not a complete transition.
                # Continuously hand off to the full destination over the final
                # 40 percent, with exact endpoints and no one-frame jump.
                # Doorway's initial radius exposes a tiny portion at p=0.
                # Ramp that local accent in from the exact outgoing plate.
                lead = float(np.clip(p/.24,0,1)); lead = lead*lead*(3-2*lead)
                raw = cv2.addWeighted(a,1-lead,raw,lead,0)
                q = float(np.clip((p-.60)/.40,0,1)); q = q*q*(3-2*q)
                return cv2.addWeighted(raw,1-q,b,q,0)
            return raw
        if kind=="threshold_frame":
            # Keep chromatic shift bounded. Animate optical intensity, not
            # source geometry; constant intensity made the old rays near-static.
            strength=.20+.22*(.5-.5*math.cos(math.tau*p))
            return apply_threshold_prism_bleed(a,(int(w*.35),int(h*.15),int(w*.65),int(h*.8)),t,ThresholdPrismParams(intensity=strength,chroma_shift_px=3,ray_count=12))
        if kind=="layered_25d":
            dx=6*math.sin(math.tau*p);dy=2*math.cos(math.tau*p)
            back=ops.warp_depth(bg,d,dx*.35,dy*.35,1.025)
            fg,al=ops.transform_plane(a,alpha,dx,dy,1.025)
            return np.uint8(np.clip(back*(1-al[...,None])+fg*al[...,None]+.5,0,255))
        if kind=="depth_warp":return np.uint8(np.clip(parallax.warp(a.astype(np.float32)/255,d,.014*math.sin(math.tau*p),.006*math.cos(math.tau*p),.75)*255+.5,0,255))
        if kind=="learned_atmosphere":
            raw=nerf.render_rgba(net,w=64,h=36,samples=10,phase=p,max_alpha=.25)
            raw=cv2.resize(raw,(w,h));al=np.clip(raw[:,:,3:],0,.25)
            rgb=raw[:,:,:3][:,:,::-1]*255
            return np.uint8(np.clip(a*(1-al)+rgb*al,0,255))
        if kind=="visualizer":return cv2.cvtColor(vis.render_frame(w,h,c),cv2.COLOR_RGB2BGR)
        raise ValueError("Unsupported frame route "+eid)
    return f,meta
def encode(path,frames,w,h,fps):
    p=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pixel_format","bgr24","-video_size",f"{w}x{h}","-framerate",str(fps),"-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","18","-pix_fmt","yuv420p",str(path)],stdin=subprocess.PIPE)
    try:
        for f in frames:p.stdin.write(np.ascontiguousarray(f).tobytes())
    finally:p.stdin.close()
    if p.wait():raise RuntimeError("Encode failed")
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(path),"-f","null","-"],check=True)
    cap=cv2.VideoCapture(str(path));count=0
    while True:
        ok,_=cap.read()
        if not ok:break
        count+=1
    cap.release();return count
def run_one(eid,inputs,out,n=24,fps=12):
    a,b,d,mask,audio,sr,provenance=inputs;out.mkdir(parents=True,exist_ok=True)
    info=entries()[eid];rec={"id":eid,"name":info["name"],"source_gate":info["current_gate"],"production_approved":False,"visual_review_required":True,"provenance":provenance,"fixture":provenance["fixture"],"run_id":os.environ.get("GITHUB_RUN_ID"),"registry_sha256":sha(REGISTRY),"recovery_code_sha256":sha(__file__)}
    if not info["route"]:
        rec.update(status="BLOCKED_EXTERNAL_OR_UNIMPLEMENTED",reason=info["notes"]);save(out/"receipt.json",rec);return rec
    controls=None
    if audio is not None:
        bus=mod("generative-engine.audio.reactive_core")
        controls=[asdict(x) for x in bus.compute_reactive(audio,sr,fps)]
        if len(controls)<n:raise ValueError("Audio shorter than proof duration")
    if eid=="FX2-AUDIO-001":
        if not controls:raise ValueError("Measured audio required")
        save(out/"controls.json",controls)
        actual=np.array([[c[k] for k in ("rms_n","onset_n","low_n","mid_n","high_n")] for c in controls])
        repeated=[asdict(x) for x in bus.compute_reactive(audio,sr,fps)]
        ok=bool(np.isfinite(actual).all() and actual.max()-actual.min()>.05 and controls==repeated)
        rec.update(status="TECHNICAL_PROOF_PASS" if ok else "TECHNICAL_PROOF_FAIL",control_frames=len(controls),deterministic=controls==repeated,controls_sha256=sha(out/"controls.json"));save(out/"receipt.json",rec);return rec
    f,meta=renderer(eid,a,b,d,mask,controls,n,fps)
    # Keep proof duration and memory bounded. Test exact raw endpoints before any encoding.
    sample=[0,n//3,2*n//3,n-1];checks=[f(i) for i in sample]
    deterministic=all(np.array_equal(x,f(i)) for i,x in zip(sample,checks))
    valid=all(x.shape==a.shape and x.dtype==np.uint8 for x in checks)
    change=max(delta(a,x) for x in checks);temporal=max(delta(x,y) for x,y in zip(checks,checks[1:]))
    endpoint_ok=True
    if info["route"]=="transition":
        endpoint_ok=np.array_equal(checks[0],a) and np.array_equal(checks[-1],b)
    path=out/"proof.mp4";count=encode(path,(f(i) for i in range(n)),a.shape[1],a.shape[0],fps)
    proof=cv2.hconcat([cv2.resize(x,(240,135)) for x in [a]+checks]);cv2.imwrite(str(out/"contact.jpg"),proof)
    ok=valid and deterministic and change>.02 and temporal>.02 and endpoint_ok and count==n
    if eid in {"FX2-TRANS-002","FX2-TRANS-004"}:
        # A correct end frame alone is insufficient. Check progression near
        # both endpoints and disclose whether the terminal seam is larger.
        tail=[f(i) for i in range(max(0,n-5),n)]
        seam=[delta(x,y) for x,y in zip(tail,tail[1:])]
        meta["tail_adjacent_deltas"]=seam
        meta["recovery_variant"]="continuous endpoint closure; original runtime remains unchanged"
        ok=ok and seam[-1] <= max(1.0,max(seam[:-1])*1.5)
    if eid=="FX2-TRANS-033":
        meta["recovery_variant"]="bounded optical intensity envelope; original implementation unchanged"
    rec.update(status="TECHNICAL_PROOF_PASS" if ok else "TECHNICAL_PROOF_FAIL",metrics={"source_delta":change,"temporal_delta":temporal,"deterministic":deterministic,"shape_valid":valid,"endpoint_exact":bool(endpoint_ok),"decoded_frames":count},proof_sha256=sha(path),contact_sha256=sha(out/"contact.jpg"),meta=meta)
    save(out/"receipt.json",rec);return rec
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--id",action="append");p.add_argument("--all",action="store_true");p.add_argument("--list",action="store_true")
    p.add_argument("--fixture",action="store_true");p.add_argument("--source",type=Path);p.add_argument("--second",type=Path);p.add_argument("--depth",type=Path);p.add_argument("--mask",type=Path);p.add_argument("--audio",type=Path)
    p.add_argument("--out",type=Path);p.add_argument("--frames",type=int,default=24);p.add_argument("--fps",type=int,default=12)
    a=p.parse_args();es=entries()
    if a.list:print(json.dumps(list(es.values()),indent=2));return
    if not a.out or not (a.id or a.all) or not 8<=a.frames<=120 or not 8<=a.fps<=30: p.error("Choose --id or --all, --out, 8–120 frames, 8–30fps")
    inp=load_inputs(a);a.out.mkdir(parents=True,exist_ok=True);cv2.setNumThreads(1);results=[]
    ids=list(es) if a.all else list(dict.fromkeys(a.id))
    for eid in ids:
        if eid not in es:p.error("Unknown recovery ID "+eid)
        out=a.out/eid
        try:r=run_one(eid,inp,out,a.frames,a.fps)
        except Exception as ex:
            out.mkdir(parents=True,exist_ok=True);r={"id":eid,"status":"EXECUTION_ERROR","error":f"{type(ex).__name__}: {ex}","production_approved":False,"fixture":a.fixture};save(out/"receipt.json",r)
        results.append(r);print("FX_RECOVERY",json.dumps({k:v for k,v in r.items() if k not in ("provenance","meta")}),flush=True)
    save(a.out/"RECOVERY_REPORT.json",{"schema":"godrender.fx-recovery-report.v1","fixture":a.fixture,"results":results,"production_gate_changed":False})
    # Expected failures are evidence in audit mode, not a reason to discard results.
    if not a.all and any(r["status"]!="TECHNICAL_PROOF_PASS" for r in results):raise SystemExit(1)
if __name__=="__main__":main()
