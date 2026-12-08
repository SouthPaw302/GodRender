"""Actual graphical renderer fixture. Never production or creative approval."""
import json,sys
from pathlib import Path
import cv2
from render.godrender_runtime import SCHEMA,render_one,sha256
from general.reusable.tools.scene_coverage import draft,validate
def main(out):
    shot={"id":"graphical","mode":"godot","scene":"worlds/scene-coverage-proof/godot/proof.tscn","seconds":1,"fx_ids":[]}
    plan=draft(shot)
    for row in plan["entries"].values():
        if row["status"]=="pending":row.update(status="excluded",reason="Synthetic graphical integration fixture; no other production input or treatment.")
    validate(plan,shot)
    data={"schema":SCHEMA,"fps":24,"width":320,"height":180,"shots":[shot],"fixture":True,"scene_coverage":{shot["id"]:plan}}
    result=render_one(data,shot,Path.cwd(),out)
    movie=out/"graphical.mp4"
    cap=cv2.VideoCapture(str(movie));frames=[]
    while True:
        ok,frame=cap.read()
        if not ok:break
        frames.append(frame)
    cap.release()
    assert len(frames)==24 and all(f.shape==(180,320,3) for f in frames)
    assert max(float(f.std()) for f in frames)>10
    assert result["godot_graphical_output"] and result["video_sha256"]==sha256(movie)
    assert "backend:godot" in result["scene_coverage"]["executed_and_consumed"]
    assert result["nonidentical_frames"]>0
    print(json.dumps(result,indent=2))
if __name__=="__main__":main(Path(sys.argv[1]))
