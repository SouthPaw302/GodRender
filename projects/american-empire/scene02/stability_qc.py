"""Scene 02 native camera proof: robust affine flow on background-feature consensus.
Measures translation velocity change; excludes cuts by analyzing each native shot independently.
This is a technical stability screen, not a creative acceptance gate.
"""
import argparse,json,math
from pathlib import Path
import cv2
import numpy as np
def measure(path,expected):
    cv2.setNumThreads(2)
    cap=cv2.VideoCapture(str(path))
    assert cap.isOpened(),path
    fps=cap.get(cv2.CAP_PROP_FPS)
    assert abs(fps-24)<.001 and int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))==1600 and int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))==900
    prev=None; velocities=[]; frame=0; valid=0
    while True:
        ok,img=cap.read()
        if not ok:break
        frame+=1
        gray=cv2.cvtColor(cv2.resize(img,(800,450),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
        if prev is not None:
            pts=cv2.goodFeaturesToTrack(prev,300,.015,8)
            v=None
            if pts is not None and len(pts)>=24:
                nxt,status,_=cv2.calcOpticalFlowPyrLK(prev,gray,pts,None,winSize=(21,21),maxLevel=3)
                if nxt is not None:
                    a=pts[status.ravel()==1];b=nxt[status.ravel()==1]
                    if len(a)>=24:
                        m,ins=cv2.estimateAffinePartial2D(a,b,method=cv2.RANSAC,ransacReprojThreshold=1.0)
                        if m is not None and int(ins.sum())>=20 and float(ins.mean())>=.55:
                            center=np.array([400.,225.])
                            v=2*(m[:,:2]@center+m[:,2]-center);valid+=1
            velocities.append(v)
        prev=gray
    cap.release()
    assert frame==expected,(path,frame,expected)
    acc=[float(np.linalg.norm(b-a)) for a,b in zip(velocities,velocities[1:]) if a is not None and b is not None]
    assert valid>=.8*(frame-1) and len(acc)>=.7*(frame-2),("insufficient motion measurement",str(path),valid,frame)
    p95=float(np.percentile(acc,95))
    return {"shot":path.stem,"frames":frame,"fps":fps,"valid_pairs":valid,"p95_velocity_change_output_px_per_frame":p95,"limit":0.8,"pass":p95<=0.8}
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--heroes",nargs="+",required=True);a=p.parse_args()
    plan=json.loads(Path("projects/american-empire/scene02/PLAN.json").read_text())
    rows=[]
    for s in plan["shots"]:
        if s["hero"] not in a.heroes:continue
        candidates=list(a.root.rglob(s["id"]+".mp4"));assert len(candidates)==1,(s["id"],candidates)
        rows.append(measure(candidates[0],s["frames"]))
    assert len(rows)==len(a.heroes)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps({"status":"technical_pass" if all(r["pass"] for r in rows) else "fail","creative_approval":False,"shots":rows},indent=2)+"\n")
    print(a.out.read_text());assert all(r["pass"] for r in rows),"camera instability exceeds provisional limit"
if __name__=="__main__":main()
