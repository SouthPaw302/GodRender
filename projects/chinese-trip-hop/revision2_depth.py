#!/usr/bin/env python3
"""Revision 2 pass 1: source-aligned Depth Anything V2 candidates and native consumption proofs."""
import argparse,hashlib,json,os,subprocess,sys,time
from pathlib import Path
import cv2,numpy as np
PIN="514ae9945498abca7c295a589694444abda76939"
ORDER=[15,5,13,2,12,9,27,31,10,29,23,14,8,11,6,7,3,18,28,30,16,33,12,5,9,23,6,29,15,10,28,17,26,32,20,19,21,22,32,26,20,32]
def sha(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for c in iter(lambda:f.read(1048576),b""):h.update(c)
    return h.hexdigest()
def dump(p,d):p.write_text(json.dumps(d,indent=2)+"\n")
def load(p):return json.loads(p.read_text())
def decode(p):return cv2.imread(str(p),cv2.IMREAD_UNCHANGED)
def save(p,im):
    if not cv2.imwrite(str(p),im):raise RuntimeError("Cannot write "+str(p))
def rows(source):
    r=sorted([x for x in load(source/"SOURCE_INVENTORY.json")["images"] if x["kind"]=="standalone"],key=lambda x:x["id"])
    assert len(r)==29 and {int(x["id"].split("-")[1]) for x in r}==set(ORDER)
    return r
def mapped_shots(aid):return [f"S{i+1:03}" for i,n in enumerate(ORDER) if n==int(aid.split("-")[1])]
def boot_engine(a):
    assert subprocess.check_output(["git","-C",str(a.engine),"rev-parse","HEAD"],text=True).strip()==PIN
    sys.path.insert(0,str(a.engine))
def generate(a):
    boot_engine(a)
    import torch
    from huggingface_hub import snapshot_download
    from general.reusable.tools.specialist_contract import provider,require_opt_in
    from scripts.run_visual_specialist import depth_map
    from render.godrender_runtime import render_one
    from render.spatial_evidence import prepare
    torch.set_num_threads(4)
    require_opt_in(load(a.order),"depth-anything")
    config=provider("depth-anything")
    root=Path(snapshot_download(config["model"],revision=config["revision"],token=False,allow_patterns=list(config["components"])+["config.json","preprocessor_config.json"]))
    components={k:sha(root/k) for k in config["components"]}
    assert components==config["components"],"Depth checkpoint digest mismatch"
    a.out.mkdir(parents=True,exist_ok=True)
    for i,row in enumerate(rows(a.source)):
        if i%8!=a.worker:continue
        begin=time.monotonic()
        aid=row["id"];folder=a.out/aid;folder.mkdir()
        source=a.source/row["path"];assert sha(source)==row["sha256"]
        img=cv2.imread(str(source),cv2.IMREAD_COLOR);assert img is not None
        h,w=img.shape[:2];assert (w,h)==(row["width"],row["height"])
        # Respect the native specialist CLI's 1024px input bound. Explicitly retain
        # the inference derivative and reproject the relative depth onto the original pixel grid.
        scale=min(1.0,1024/max(w,h));iw,ih=round(w*scale),round(h*scale)
        bounded=cv2.resize(img,(iw,ih),interpolation=cv2.INTER_AREA) if scale<1 else img
        bp=folder/"inference_input.png";save(bp,bounded)
        small=depth_map(cv2.cvtColor(bounded,cv2.COLOR_BGR2RGB),root)
        assert small.dtype==np.uint16 and small.shape==(ih,iw) and int(small.max())>int(small.min())
        sp=folder/"inference_depth.png";save(sp,small)
        depth=cv2.resize(small,(w,h),interpolation=cv2.INTER_LINEAR)
        dp=folder/"depth.png";save(dp,depth)
        verified=decode(dp);assert verified.dtype==np.uint16 and verified.shape==(h,w) and np.array_equal(verified,depth)
        pcts=[float(v) for v in np.percentile(depth,[2,10,25,50,75,90,98])]
        assert pcts[-1]-pcts[0]>1000
        bands=[float(np.mean(depth<21845)),float(np.mean((depth>=21845)&(depth<43690))),float(np.mean(depth>=43690))]
        preview=cv2.applyColorMap((depth/257).astype(np.uint8),cv2.COLORMAP_TURBO)
        preview=cv2.hconcat([cv2.resize(img,(512,288)),cv2.resize(preview,(512,288))]);pp=folder/"preview.jpg";save(pp,preview)
        # Relative depth is not semantic segmentation or metric distance.
        receipt={"schema":"godrender.revision2.depth-pass.v1","status":"TECHNICAL_DEPTH_PASS_VISUAL_REVIEW_PENDING","asset_id":aid,"shots":mapped_shots(aid),
           "provider":"depth-anything","model":config["model"],"model_revision":config["revision"],"components":components,"engine_commit":PIN,
           "source_commit":os.environ["GITHUB_SHA"],"run_id":int(os.environ["GITHUB_RUN_ID"]),"run_attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),"worker":a.worker,
           "source_sha256":row["sha256"],"source_path":row["path"],"width":w,"height":h,"inference_width":iw,"inference_height":ih,
           "inference_input_sha256":sha(bp),"inference_depth_sha256":sha(sp),"pixel_convention":"relative_inverse_depth_near_is_high","outputs":{"depth.png":sha(dp),"preview.jpg":sha(pp)},
           "alignment":"bounded inference input resized from exact original; 16-bit prediction bilinearly reprojected to original grid",
           "relative_depth_percentiles":pcts,"relative_depth_band_fractions":{"far":bands[0],"middle":bands[1],"near":bands[2]},
           "metric_depth":False,"semantic_planes_verified":False,"human_visual_approval":False,"fallback":False}
        if aid=="art-19":
            # Same explicit crop as Revision 1, aligned to the original source grid.
            cw=round(h*16/9);x=(w-cw)//2
            ci=folder/"crop_source.png";cd=folder/"crop_depth.png";save(ci,img[:,x:x+cw]);save(cd,depth[:,x:x+cw])
            receipt["rev1_crop"]={"box":[x,0,x+cw,h],"source_sha256":sha(ci),"depth_sha256":sha(cd)}
        # Representative actual depth-consumption test using the native runtime.
        if aid in ("art-06","art-13","art-15","art-26"):
            spatial_receipt={"provider":"depth-anything","source_sha256":row["sha256"],"width":w,"height":h,"pixel_convention":receipt["pixel_convention"],"outputs":{"depth.png":sha(dp)}}
            move=prepare(img,{"depth-anything":(dp,spatial_receipt)})
            moved=move(img,8.0,-3.0,1.035);assert moved.shape==img.shape
            delta=float(np.mean(cv2.absdiff(img,moved)));assert delta>0.25
            shot={"id":aid,"mode":"still_fx","seconds":2,"image":{"path":row["path"],"sha256":row["sha256"]},"camera_move":[[1.01,.5,.5],[1.055,.52,.49]],"fx_ids":[]}
            proof=render_one({"width":960,"height":540,"fps":24},shot,a.source,folder/"native-proof",spatial={"depth-anything":(dp,spatial_receipt)})
            assert proof["frames"]==48 and proof["nonidentical_frames"]>0 and proof["spatial_inputs"][0]["outputs"]["depth.png"]==sha(dp)
            receipt["native_consumption"]={"receipt":proof,"mean_pixel_delta":delta,"video_sha256":sha(folder/"native-proof"/(aid+".mp4"))}
        receipt["seconds"]=round(time.monotonic()-begin,3)
        dump(folder/"receipt.json",receipt)
        print("REV2 DEPTH PASS",aid,len(receipt["shots"]),receipt["outputs"]["depth.png"],flush=True)
def collect(a):
    a.out.mkdir(parents=True,exist_ok=True)
    inv={r["id"]:r for r in rows(a.source)}
    receipts=[];coverage={};tiles=[]
    for aid,row in sorted(inv.items()):
        matches=list(a.shards.glob("depth-worker-*/"+aid))
        assert len(matches)==1,(aid,matches)
        f=matches[0];r=load(f/"receipt.json")
        assert r["asset_id"]==aid and r["source_sha256"]==row["sha256"] and r["engine_commit"]==PIN and r["fallback"] is False
        assert r["run_id"]==int(os.environ["GITHUB_RUN_ID"])
        assert r["shots"]==mapped_shots(aid)
        for k,v in r["outputs"].items():assert sha(f/k)==v
        assert sha(f/"inference_input.png")==r["inference_input_sha256"] and sha(f/"inference_depth.png")==r["inference_depth_sha256"]
        depth=decode(f/"depth.png");assert depth.dtype==np.uint16 and depth.shape==(row["height"],row["width"])
        assert r["relative_depth_percentiles"][-1]-r["relative_depth_percentiles"][0]>1000
        for s in r["shots"]:
            assert s not in coverage;coverage[s]={"asset_id":aid,"source_sha256":r["source_sha256"],"depth_sha256":r["outputs"]["depth.png"]}
        tile=cv2.resize(cv2.imread(str(f/"preview.jpg")),(512,144))
        cv2.putText(tile,aid,(8,19),cv2.FONT_HERSHEY_SIMPLEX,.52,(255,255,255),1,cv2.LINE_AA);tiles.append(tile)
        if "native_consumption" in r:
            assert sha(f/"native-proof"/(aid+".mp4"))==r["native_consumption"]["video_sha256"]
        receipts.append(r)
    assert set(coverage)=={f"S{i:03}" for i in range(1,43)}
    while len(tiles)%2:tiles.append(np.zeros_like(tiles[0]))
    save(a.out/"DEPTH_CONTACT_SHEET.jpg",cv2.vconcat([cv2.hconcat(tiles[i:i+2]) for i in range(0,len(tiles),2)]))
    dump(a.out/"DEPTH_PASS_RECEIPT.json",{"status":"TECHNICAL_PASS_VISUAL_REVIEW_PENDING","engine_commit":PIN,"run_id":int(os.environ["GITHUB_RUN_ID"]),"assets_verified":len(receipts),"shot_placements_covered":len(coverage),"native_motion_proofs":sum("native_consumption" in r for r in receipts),"shot_depth_index":coverage,"receipts":receipts,"human_visual_approval":False})
    print("REVISION 2 DEPTH PASS",len(receipts),len(coverage),sum("native_consumption" in r for r in receipts),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["generate","collect"]);p.add_argument("--engine",type=Path);p.add_argument("--source",type=Path,required=True);p.add_argument("--order",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--worker",type=int);p.add_argument("--shards",type=Path)
    a=p.parse_args();{"generate":generate,"collect":collect}[a.mode](a)
