"""Hash-bound texture and analysis bridge for the existing native Godot renderer."""
from __future__ import annotations
import hashlib,json,shutil
from pathlib import Path
from general.reusable.tools.specialist_contract import provider
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def prepare(shot,root,directory):
    root=Path(root).resolve();directory=Path(directory)
    records=shot.get("godot_inputs",{})
    if not isinstance(records,dict) or "source" not in records:raise ValueError("bound Godot shot needs source")
    allowed={"source","depth","subject","analysis","window","lamp","phone","foreground","clean","bolt","variant"}
    if set(records)-allowed:raise ValueError("unknown Godot input role")
    paths={}
    for role,row in records.items():
        if not isinstance(row,dict) or not isinstance(row.get("path"),str):raise ValueError("invalid Godot input")
        path=(root/row["path"]).resolve()
        if root not in path.parents or not path.is_file() or sha(path)!=row.get("sha256"):raise ValueError("Godot input hash/path mismatch: "+role)
        dst=directory/(role+path.suffix.lower());shutil.copyfile(path,dst);paths[role]=str(dst)
    source=records["source"]["sha256"];spatial=[]
    if {"depth","subject"} & records.keys():
        if "analysis" not in paths:raise ValueError("spatial provenance required")
        evidence=json.loads(Path(paths["analysis"]).read_text())
        if evidence.get("source_sha256")!=source:raise ValueError("analysis has wrong source")
        for role,ident in (("depth","depth-anything"),("subject","sam2")):
            if role not in paths:continue
            row=evidence.get("models",{}).get(ident,{})
            if row.get("sha256")!=records[role]["sha256"] or row.get("model_revision")!=provider(ident)["revision"]:raise ValueError("spatial model or artifact binding mismatch: "+ident)
            original=row.get("receipt")
            if original is not None:
                from general.reusable.tools.specialist_contract import IMAGE_OUTPUTS,verify_receipt
                import tempfile
                if original.get("provider")!=ident or original.get("source_sha256")!=source or original.get("outputs",{}).get(IMAGE_OUTPUTS[ident])!=row["sha256"]:raise ValueError("reviewed sidecar provenance mismatch")
                with tempfile.TemporaryDirectory() as tmp:
                    shutil.copyfile(paths[role],Path(tmp)/IMAGE_OUTPUTS[ident]);verify_receipt(original,original,Path(tmp))
                spatial.append(original)
            else:
                spatial.append({"provider":ident,"source_sha256":source,"model_revision":row["model_revision"],"output_sha256":row["sha256"],"analysis_sha256":records["analysis"]["sha256"]})
    variant=shot.get("reference_variant")
    if ("variant" in paths)!=(variant is not None):raise ValueError("reference variant requires matching lineage")
    if variant:
        receipt=variant["receipt"];profile=provider("flux-edit-cpu")
        expected={"schema":"godrender.flux-reference-edit.v1","provider":"flux-cpu","operation":"image_reference_edit","source_sha256":source,"output_sha256":records["variant"]["sha256"],"model_revision":profile["revision"],"engine_sha256":profile["engine_sha256"],"usage":"noncommercial_evaluation","original_preserved":True}
        if any(receipt.get(k)!=v for k,v in expected.items()) or variant.get("review")!="environment_only" or not 0<shot.get("godot_parameters",{}).get("variant_weight",0)<=.5:raise ValueError("reference-conditioned asset lineage or treatment mismatch")
    params=shot.get("godot_parameters",{})
    if not isinstance(params,dict):raise ValueError("Godot parameters must be an object")
    config={"paths":paths,"hashes":{k:v["sha256"] for k,v in records.items()},"parameters":params,"reference_variant":variant}
    path=directory/"bound_inputs.json";path.write_text(json.dumps(config,sort_keys=True))
    return path,config,spatial
def verify(config,receipt_path):
    data=json.loads(Path(receipt_path).read_text())
    expected={k:v for k,v in config["hashes"].items() if k!="analysis"}
    if data.get("loaded_textures")!=expected or data.get("parameters")!=config["parameters"]:raise ValueError("native scene did not consume the exact bound inputs/parameters")
    return {"loaded_textures":expected,"parameters":data["parameters"],"receipt_sha256":sha(receipt_path),"reference_variant":config.get("reference_variant")}
