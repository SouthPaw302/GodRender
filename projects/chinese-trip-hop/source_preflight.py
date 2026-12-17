#!/usr/bin/env python3
"""Restore verified repository media and gather fresh native source evidence."""
from pathlib import Path
import argparse, hashlib, json, os, subprocess, sys
from PIL import Image
ROOT=Path(__file__).resolve().parents[2]
PROJECT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    source=a.out/"restored"
    subprocess.run([sys.executable,str(PROJECT/"restore_source.py"),"--out",str(source)],check=True)
    storage=json.loads((PROJECT/"STORAGE_MANIFEST.json").read_text())
    invpath=source/"SOURCE_INVENTORY.json"
    assert sha(invpath)==storage["inventory"]["sha256"]
    assert sha(PROJECT/"LYRICS.md")==storage["lyrics"]["sha256"]
    inv=json.loads(invpath.read_text())
    assert len(inv["images"])==33
    for item in inv["images"]:
        with Image.open(source/item["path"]) as im:
            assert im.size==(item["width"],item["height"])
            im.verify()
    target=source/inv["audio"]["path"]
    probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(target)]))
    subprocess.run(["ffmpeg","-v","error","-xerror","-i",str(target),"-f","null","-"],check=True)
    receipt={"status":"SOURCE_INTEGRITY_PASS","image_count":33,"audio_sha256":sha(target),"inventory_sha256":sha(invpath),"lyrics_sha256":sha(PROJECT/"LYRICS.md"),"source_commit":os.environ.get("GITHUB_SHA"),"run_id":os.environ.get("GITHUB_RUN_ID"),"audio_probe":probe}
    (a.out/"source_receipt.json").write_text(json.dumps(receipt,indent=2))
    print("GODRENDER SOURCE INTEGRITY PASS",sha(target))
    from general.reusable.tools.music_beat_worker import analyze_music
    from general.reusable.tools.model_registry import ModelRegistry
    result=analyze_music(target,registry=ModelRegistry.load(repo_root=ROOT))
    assert result["engine"]=="beat_this_onnx" and not result["model_resolution"]["used_fallback"]
    assert result["beat_positions_seconds"] and result["downbeat_positions_seconds"]
    result.update(source_sha256=sha(target),source_commit=os.environ.get("GITHUB_SHA"),run_id=os.environ.get("GITHUB_RUN_ID"),lyric_alignment_complete=False)
    (a.out/"beat-this.json").write_text(json.dumps(result,indent=2))
    print("FRESH BEAT THIS ONNX PASS",result["bpm"],len(result["beat_positions_seconds"]))
if __name__=="__main__": main()
