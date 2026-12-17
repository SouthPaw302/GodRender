"""Restore original song media from committed binary parts. No credentials required."""
import argparse, hashlib, io, json, zipfile
from pathlib import Path
def sha(b):
    return hashlib.sha256(b).hexdigest()
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    m=json.loads((root/"STORAGE_MANIFEST.json").read_text())
    parts=root/"source-parts"
    count=m["repository_source"]["part_count"]
    archive=b"".join((parts/f"source-{i:03d}.bin").read_bytes() for i in range(count))
    if len(archive)!=m["source_package"]["size_bytes"] or sha(archive)!=m["source_package"]["sha256"]:
        raise SystemExit("Source archive checksum mismatch")
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        ib=z.read("SOURCE_INVENTORY.json")
        if sha(ib)!=m["inventory"]["sha256"]: raise SystemExit("Inventory checksum mismatch")
        inv=json.loads(ib)
        rows=[inv["audio"]]+inv["images"]
        payload={"SOURCE_INVENTORY.json":ib}
        for row in rows:
            path=row["path"]
            q=Path(path)
            if q.is_absolute() or ".." in q.parts: raise SystemExit("Unsafe path")
            b=z.read(path)
            if len(b)!=row["size_bytes"] or sha(b)!=row["sha256"]: raise SystemExit("Media mismatch: "+path)
            payload[path]=b
        args.out.mkdir(parents=True,exist_ok=True)
        for path,b in payload.items():
            dst=args.out/path
            dst.parent.mkdir(parents=True,exist_ok=True)
            if dst.exists() and dst.read_bytes()!=b: raise SystemExit("Refusing overwrite: "+path)
            dst.write_bytes(b)
        print("SOURCE RESTORE PASS",len(rows),"media files",sha(archive))
if __name__=="__main__": main()
