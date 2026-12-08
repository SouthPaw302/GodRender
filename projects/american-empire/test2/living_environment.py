"""Private source-specific preview adapter. Existing pinned GR depth/SAM and FX, no main changes."""
import os, json, hashlib, io, zipfile, pathlib, sys, subprocess, math, shutil
from pathlib import Path
P=Path("projects/american-empire/test2")
PLAN=json.loads((P/"PLAN.json").read_text())
PLAN["preview_shots"]=[s["id"] for s in PLAN["shots"]]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,d):Path(p).write_text(json.dumps(d,indent=2))
def download(file_id,dst,digest):
    # The user explicitly authorized public staging of this exact verified plate package.
    # No original archive, score, or unrelated Drive contents are published.
    parts=sorted((P/"staged").glob("plates.part*"))
    if len(parts)!=21: raise RuntimeError("Expected 21 exact source chunks")
    with open(dst,"wb") as f:
        for part in parts:
            f.write(part.read_bytes())
    if dst.stat().st_size!=15869751 or sha(dst)!=digest:
        raise RuntimeError("Staged source checksum failed")
def prepare(out,with_audio=False):
    out.mkdir(parents=True,exist_ok=True);z=out/"plates.zip"
    download("1lONOPnWhIGPILygblLtPIA3ZDZVoUvdN",z,PLAN["plates_sha256"])
    with zipfile.ZipFile(z) as f:
        for a in PLAN["assets"]:
            path=out/a["file"];path.write_bytes(f.read(a["file"]));assert sha(path)==a["sha256"]
    if with_audio:
        z=out/"audio.zip";download("1MEpGFZ0f7S85H_iXKGttq1Q6pz7dkh6n",z,PLAN["audio_sha256"])
        with zipfile.ZipFile(z) as f:
            for name in ("preview_mix.wav","captions.srt","mix_receipt.json"): (out/name).write_bytes(f.read(name))
    print("PRIVATE SOURCE HASH PASS: six original plates")
def seal(directory,output):
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w",zipfile.ZIP_DEFLATED) as z:
        for f in sorted(directory.rglob("*")):
            if f.is_file():z.write(f,str(f.relative_to(directory)))
    k=os.urandom(32);nonce=os.urandom(12)
    pub=serialization.load_pem_public_key((P/"preview_public.pem").read_bytes())
    wrapped=pub.encrypt(k,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
    output.parent.mkdir(parents=True,exist_ok=True);output.write_bytes(b"GRP2"+len(wrapped).to_bytes(2,"big")+wrapped+nonce+AESGCM(k).encrypt(nonce,b.getvalue(),b"GodRender AE test2"))
    print("PRIVATE ENCRYPTED ARTIFACT SHA256",sha(output))
def analyze(plate,a,out):
    import cv2, numpy as np, torch
    from huggingface_hub import snapshot_download
    from general.reusable.tools.specialist_contract import provider,require_opt_in
    from scripts.run_visual_specialist import depth_map,subject_mask
    order=json.loads(Path("projects/american-empire/OPERATING_ORDER.json").read_text())
    image=cv2.imread(str(plate));assert image.shape[:2]==(941,1672)
    proxy=cv2.resize(image,(1024,576),interpolation=cv2.INTER_AREA);rgb=cv2.cvtColor(proxy,cv2.COLOR_BGR2RGB)
    out.mkdir(parents=True,exist_ok=True)
    evidence={"hero":a["id"],"source_sha256":sha(plate),"proxy_size":[1024,576],"proxy_sha256":hashlib.sha256(proxy.tobytes()).hexdigest(),"analysis":"private source-derived sidecars; original untouched","models":{}}
    for name in ("depth-anything","sam2"):
        if name=="sam2" and not a["subject_box"]:continue
        require_opt_in(order,name);cfg=provider(name);names=list(cfg["components"])
        if name=="depth-anything":names+=["config.json","preprocessor_config.json"]
        model=Path(snapshot_download(cfg["model"],revision=cfg["revision"],token=False,allow_patterns=names))
        for n,d in cfg["components"].items():assert sha(model/n)==d
        if name=="depth-anything":
            result=depth_map(rgb,model);filename="depth.png"
        else:
            assert os.environ["SAM_REVISION"]==cfg["engine_revision"]
            box=[round(v*(1024 if i%2==0 else 576)) for i,v in enumerate(a["subject_box"])]
            result=subject_mask(rgb,model/names[0],box);filename="subject.png"
        assert result.shape==(576,1024) and cv2.imwrite(str(out/filename),result)
        evidence["models"][name]={"model_revision":cfg["revision"],"sha256":sha(out/filename)}
    write(out/"analysis.json",evidence)
def render(plate,a,analysis,out):
    import cv2,numpy as np
    from general.reusable.fx_v2.executor import FXExecutor
    from general.reusable.fx_v2.runtime import FXContext
    from importlib import import_module
    plane=import_module("general.reusable.depth-parallax-25d.depth_parallax_25d")
    W,H=1280,720;im=cv2.resize(cv2.imread(str(plate)),(W,H),interpolation=cv2.INTER_AREA)
    depth=cv2.resize(cv2.imread(str(analysis/"depth.png"),cv2.IMREAD_UNCHANGED).astype(np.float32)/65535,(W,H))
    protect=np.zeros((H,W),np.float32)
    if (analysis/"subject.png").exists():
        mask=cv2.resize(cv2.imread(str(analysis/"subject.png"),0),(W,H),interpolation=cv2.INTER_NEAREST)
        protect=cv2.GaussianBlur(cv2.dilate(mask,np.ones((13,13),np.uint8)).astype(np.float32)/255,(0,0),3)
    def region(poly,feather=2.5):
        m=np.zeros((H,W),np.uint8);cv2.fillPoly(m,[np.array([(int(x*W),int(y*H)) for x,y in poly],np.int32)],255)
        return cv2.GaussianBlur(m.astype(np.float32)/255,(0,0),feather)
    def rect(x0,y0,x1,y1):return region([(x0,y0),(x1,y0),(x1,y1),(x0,y1)])
    # Authored window and nearest-plane boundaries derived from restored artwork; subject exclusion is mandatory.
    hid=a["id"]
    window={"H01":rect(0,0,1,1),"H02":rect(.56,.025,.90,.53),"H03":rect(.52,.02,.90,.65),"H04":rect(.60,.02,.94,.75),"H05":rect(.58,.02,.90,.79),"H06":rect(.52,.02,.90,.85)}[hid]
    if hid!="H01":window*=1-protect
    fg={"H01":region([(0,0),(.24,0),(.35,.35),(.40,.70),(.28,1),(0,1)]),"H02":region([(0,.73),(.60,.72),(.64,.93),(.48,1),(0,1)]),"H03":rect(0,.83,.34,1),"H04":rect(0,.02,.12,.92),"H05":rect(0,.80,.34,1),"H06":rect(0,.84,.27,1)}[hid]
    fg*=1-protect
    # Use depth evidence to restrict the near plane, not to warp the complete drawing.
    fg*=np.clip((depth-.30)/.45,.15,1)
    fg=cv2.GaussianBlur(cv2.erode(fg,np.ones((13,13),np.uint8)),(0,0),4)
    lamp={"H01":rect(.03,.25,.25,.60),"H02":rect(0,.01,.20,.40),"H03":rect(0,.16,.12,.48),"H04":rect(.08,.22,.27,.64),"H05":rect(0,.20,.13,.60),"H06":rect(0,.19,.13,.55)}[hid]*(1-protect)
    # Baked H05 bolt: identify bright, cool branch pixels in sky only, then reconstruct those thin line pixels.
    clean=im.copy();bolt=np.zeros((H,W),np.float32)
    if hid=="H05":
        b,g,r=cv2.split(im);sky=rect(.57,.015,.92,.43);lum=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
        bright=((lum>177)&(b.astype(np.int16)>=r.astype(np.int16)-7)&(sky>.7)).astype(np.uint8)*255
        top=cv2.morphologyEx(lum,cv2.MORPH_TOPHAT,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(15,15)))
        bright[(top<23)]=0
        bright=cv2.dilate(bright,np.ones((5,5),np.uint8));clean=cv2.inpaint(im,bright,4,cv2.INPAINT_TELEA)
        bolt=cv2.GaussianBlur(bright.astype(np.float32)/255,(0,0),1.4)
    def blend(a,b,m):return np.rint(a*(1-m[...,None])+b*m[...,None]).clip(0,255).astype(np.uint8)
    def ease(p):return p*p*(3-2*p)
    fx=FXExecutor(seed=302,consumer="ae_test2_living_environment")
    farfx=FXExecutor(seed=814,consumer="ae_test2_far_rain")
    yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
    highlight=np.clip((cv2.cvtColor(im,cv2.COLOR_BGR2GRAY).astype(np.float32)/255-.40)/.45,0,1)
    window=np.maximum.reduce([rect(*r) for r in {"H01":[(0,0,1,1)],"H02":[(.55,.015,.675,.48),(.70,.015,.905,.48)],"H03":[(.535,.015,.66,.73),(.704,.015,.92,.73)],"H04":[(.65,.015,.91,.96)],"H05":[(.578,.015,.92,.90)],"H06":[(.532,.015,.70,.83),(.754,.015,.987,.97)]}[hid]])*(1-protect)
    phone=region([(.16,.67),(.31,.655),(.425,.755),(.38,.845),(.245,.835),(.15,.755)],2)*(1-protect)
    out.mkdir(parents=True,exist_ok=True);receipts=[]
    for s in PLAN["shots"]:
        if s["hero"]!=hid or s["id"] not in PLAN["preview_shots"]:continue
        sid=s["id"];n=s["frames"];v=out/(sid+".mp4")
        enc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","bgr24","-s","1280x720","-r","24","-i","-","-an","-c:v","libx264","-preset","veryfast","-crf","17","-pix_fmt","yuv420p",str(v)],stdin=subprocess.PIPE)
        first=None;changed=0;effects=set();activity=[];previous=None
        for i in range(n):
            t=s["start"]+i/24;q=ease(i/max(n-1,1));ctx=FXContext(t=t,duration=80,frame_index=round(t*24),fps=24,energy=.28,transient=.1)
            f=clean.copy()
            if hid=="H05":
                pulse=(math.exp(-abs(t-58.35)*(17 if t<58.35 else 3.5))) if t>58.06 else 0
                f=blend(f,im,bolt*min(1,pulse))
                if pulse>.003:
                    glow=window*.25*pulse+lamp*.065*pulse
                    f=np.clip(f.astype(np.float32)*(1+glow[...,None])+glow[...,None]*18,0,255).astype(np.uint8)
            # Different rain speeds; all interior rain constrained to the window and outside protection mask.
            farctx=FXContext(t=t*.58,duration=80,frame_index=round(t*24),fps=24,energy=.18,transient=.1)
            far=farfx.apply_frame("FX2-ATM-002",f,farctx,params={"roi":[0,0,1,1],"strength":1.25})
            f=blend(f,far,window*(.50+.50*(1-depth))*.53)
            rain=fx.apply_frame("FX2-ATM-002",f,ctx,params={"roi":[0,0,1,1],"strength":2.4})
            f=blend(f,rain,window*(.60+.40*depth)*.78);effects.add("FX2-ATM-002")
            if hid=="H01":
                haze=fx.apply_frame("FX2-ATM-001",f,ctx,params={"roi":[.28,.02,1,.55],"strength":.70})
                f=blend(f,haze,rect(.28,.02,1,.55)*.62);effects.add("FX2-ATM-001")
                wet=fx.apply_frame("FX2-SURFACE-023",f,ctx);f=blend(f,wet,rect(.49,.65,.87,1)*.62*highlight);effects.add("FX2-SURFACE-023")
            else:
                light=fx.apply_frame("FX2-LIGHT-001",f,ctx,params={"roi":[0,.02,.20,.6],"strength":.65})
                f=blend(f,light,lamp);effects.add("FX2-LIGHT-001")
            # Independent glass illumination and device motion, before camera transform.
            glints=(.5+.5*np.sin(yy/17-t*5.5+xx/29))**9*((.5+.5*np.cos(xx/13+t*.8))**3)
            shine=window*highlight*glints*19
            f=np.clip(f.astype(np.float32)+shine[...,None]*np.array([1.05,1.,.84],np.float32),0,255).astype(np.uint8)
            if sid=="S03" and 12.50<=t<=13.20:
                tau=t-12.50;amp=2.4*math.sin(tau*math.pi/.083333)*min(1,tau/.08,(.70-tau)/.08)
                moved,alpha=plane.transform_plane(f,phone,amp,0,1.)
                f=blend(f,moved,np.minimum(alpha,phone))
            if sid=="S06":
                curtain=rect(.44,.015,.525,.51)*(1-protect)
                flowing=fx.apply_frame("FX2-MOTION-002",f,ctx,params={"roi":[.44,.015,.525,.51],"strength":1.5})
                f=blend(f,flowing,curtain);effects.add("FX2-MOTION-002")
            if hid=="H05" and t>=58.35:
                elapsed=t-58.35;glow=window*math.exp(-elapsed*4)*.14+lamp*math.exp(-elapsed*1.6)*.10
                f=np.clip(f.astype(np.float32)+glow[...,None]*np.array([96.,86.,72.],np.float32),0,255).astype(np.uint8)
            if previous is not None:activity.append(float(np.mean(cv2.absdiff(previous,f))))
            previous=f.copy()
            # Very restrained relative plane transforms; no whole-frame pseudo-depth warp.
            if sid in ("S01","S02","S03","S04","S06","S08"):
                dx={"S01":22,"S02":12,"S03":0,"S04":10,"S06":8,"S08":2}[sid]*q
                dy=4*q if sid=="S03" else 0
                moved,alpha=plane.transform_plane(f,fg,dx,dy,1.)
                f=blend(f,moved,np.minimum(alpha,fg))
            zoom,tx,ty=1.015,0.,0.
            if sid=="S01":zoom=1.055;tx=-(q-.5)*.037*W
            elif sid=="S02":zoom=1.10+.037*q;tx=.027*W
            elif sid=="S03":zq=ease(max(0,min(1,(t-12.5)/5.2)));zoom=1.04+.038*zq;ty=-.016*H*zq;tx=.016*W*zq
            elif sid=="S04":zoom=1.06;tx=.014*W*(1-2*q)
            elif sid=="S05":zoom=1.025+.025*ease(max(0,min(1,(t-25.3966)/5.5)))
            elif sid=="S06":zoom=1.055;tx=(q-.5)*.035*W
            elif sid=="S07":zoom=1.025
            elif sid=="S12":zoom=1.018;f=np.clip(f.astype(np.float32)*max(0,min(1,(79.958333333-t)/(79.958333333-77.5))),0,255).astype(np.uint8)
            elif sid=="S08":zq=ease(max(0,min(1,(t-49.16)/1.34)));zoom=1.07+.035*zq;tx=.008*W
            elif sid=="S09":zoom=1.015
            elif sid=="S10":zoom=1.065-.014*q
            elif sid=="S11":zoom=1.018;f=np.clip(f.astype(np.float32)+window[...,None]*q*2.5,0,255).astype(np.uint8)
            M=cv2.getRotationMatrix2D((W/2,H/2),0,zoom);M[0,2]+=tx;M[1,2]+=ty
            f=cv2.warpAffine(f,M,(W,H),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REFLECT101)
            if first is None:first=f.copy()
            elif np.mean(cv2.absdiff(first,f))>.15:changed+=1
            enc.stdin.write(f.tobytes())
        enc.stdin.close();assert enc.wait(timeout=120)==0 and changed>0
        receipts.append({"shot":sid,"source_sha256":a["sha256"],"frames":n,"moving_frames":changed,"sha256":sha(v),"canonical_fx":sorted(effects),"mean_pre_camera_temporal_delta":float(np.mean(activity)),"independent_rain_fields":2,"creative_status":"needs_review","note":"Conservative authored transform; baked lightning suppression candidate requires inspection."})
    write(out/"shots.json",receipts)
if __name__=="__main__":
    root=Path(os.environ["RUNNER_TEMP"])/"test2-private"
    mode=sys.argv[1]
    if mode=="preflight":
        prepare(root);print("AUTHORIZED PUBLIC PLATE STAGING PASS; original score and separate stems remain local for preview mux")
    elif mode=="hero":
        a=next(x for x in PLAN["assets"] if x["id"]==sys.argv[2]);prepare(root)
        result=root/"results";result.mkdir()
        analyze(root/a["file"],a,result/"analysis")
        render(root/a["file"],a,result/"analysis",result/"shots")
        seal(result,Path(os.environ["RUNNER_TEMP"])/"sealed"/(a["id"]+".grenc"))
