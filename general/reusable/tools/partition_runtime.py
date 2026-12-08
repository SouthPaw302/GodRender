"""Explicit ONNX graph-boundary partitioning, adapted from NeuralMesh stage 24.

No production model is authorized by the synthetic proof. Workers exchange bounded,
hash-pinned tensor artifacts, not a live peer transport or a shared queue.
"""
from __future__ import annotations
import hashlib,json,os
from pathlib import Path
from .scene_coverage import ROOT,digest
from .mesh_worker import file_sha,measure,verify

SCHEMA="godrender.onnx-partition.v1"
MAX_FILE=256*1024**2
MAX_TENSOR=64*1024**2
def _json(path,record):Path(path).write_text(json.dumps(record,sort_keys=True,indent=2)+"\n")
def _safe(path):
    path=Path(path)
    if not path.is_file() or not 0<path.stat().st_size<=MAX_FILE:raise ValueError("partition artifact missing or too large")
    return path
def _load(path):
    import numpy as np
    import zipfile
    path=_safe(path)
    with zipfile.ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist())>MAX_TENSOR or len(z.infolist())>64:raise ValueError("partition tensor archive exceeds bound")
    with np.load(path,allow_pickle=False) as arrays:
        rows={k:arrays[k] for k in arrays.files}
    if any(v.dtype.kind not in "biuf" or v.nbytes>MAX_TENSOR or not np.isfinite(v).all() for v in rows.values()):raise ValueError("invalid tensor packet")
    return rows
def _session(path):
    import onnxruntime as ort
    options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1
    options.graph_optimization_level=ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    return ort.InferenceSession(str(_safe(path)),sess_options=options,providers=["CPUExecutionProvider"])
def _infer(path,feed):
    s=_session(path);names=[x.name for x in s.get_outputs()]
    return dict(zip(names,s.run(names,{x.name:feed[x.name] for x in s.get_inputs()})))
def _save(path,data):
    import numpy as np
    np.savez(path,**data);_load(path)
def prepare(model,expected_sha,boundary,inputs,out):
    import onnx
    from onnx.utils import Extractor
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    model=_safe(model);inputs=_safe(inputs)
    if file_sha(model)!=expected_sha:raise ValueError("model graph hash mismatch")
    graph=onnx.load(str(model),load_external_data=False)
    if any(t.data_location==onnx.TensorProto.EXTERNAL for t in graph.graph.initializer):raise ValueError("external-data graphs need explicit separate proof")
    if any(a.type in (onnx.AttributeProto.GRAPH,onnx.AttributeProto.GRAPHS) for n in graph.graph.node for a in n.attribute):raise ValueError("control flow partition not supported")
    onnx.checker.check_model(graph)
    graph=onnx.shape_inference.infer_shapes(graph)
    original=[v.name for v in graph.graph.input];outputs=[v.name for v in graph.graph.output]
    if boundary in original+outputs or not any(boundary==v.name and v.type.HasField("tensor_type") for v in graph.graph.value_info):raise ValueError("boundary needs inferred internal tensor")
    ex=Extractor(graph);left=ex.extract_model(original,[boundary]);right=ex.extract_model([boundary]+original,outputs)
    if not left.graph.node or not right.graph.node:raise ValueError("empty partition")
    produced=lambda g:{v for n in g.graph.node for v in n.output if v}
    if produced(left)&produced(right):raise ValueError("boundary leaves duplicated computational nodes")
    onnx.checker.check_model(left);onnx.checker.check_model(right)
    onnx.save(left,str(out/"prefix.onnx"));onnx.save(right,str(out/"suffix.onnx"))
    import shutil
    shutil.copyfile(inputs,out/"inputs.npz")
    feed=_load(inputs)
    if set(feed)!=set(original):raise ValueError("fixture input identities differ from model")
    _save(out/"baseline.npz",_infer(model,feed))
    weights=lambda g:{t.name:t.ByteSize() for t in g.graph.initializer}
    a,b=weights(left),weights(right)
    manifest={"schema":SCHEMA,"model_sha256":expected_sha,"boundary":boundary,"input_names":original,"output_names":outputs,
              "backend":"onnxruntime_cpu_no_graph_optimization","shared_initializer_bytes":sum(a[k] for k in a.keys()&b.keys()),
              "prefix_initializer_bytes":sum(a.values()),"suffix_initializer_bytes":sum(b.values()),
              "files":{n:file_sha(out/n) for n in ("prefix.onnx","suffix.onnx","inputs.npz","baseline.npz")}}
    _json(out/"partition.json",manifest);return manifest
def manifest(bundle):
    root=Path(bundle);record=json.loads(_safe(root/"partition.json").read_text())
    if record.get("schema")!=SCHEMA or set(record.get("files",{}))!={"prefix.onnx","suffix.onnx","inputs.npz","baseline.npz"}:raise ValueError("invalid partition manifest")
    if any(file_sha(_safe(root/name))!=sha for name,sha in record["files"].items()):raise ValueError("partition artifact hash mismatch")
    return record
def worker(bundle,phase,out,*,upstream=None,run_id,attempt,commit,job):
    root=Path(bundle);record=manifest(root);out=Path(out);out.mkdir(parents=True,exist_ok=False)
    feed=_load(root/"inputs.npz");parent=None
    if phase=="suffix":
        parent=validate_result(upstream,record,"prefix",run_id=run_id,attempt=attempt,commit=commit)
        feed.update(_load(Path(upstream)/"tensors.npz"))
    elif phase!="prefix":raise ValueError("invalid shard")
    data=_infer(root/(phase+".onnx"),feed)
    expected=[record["boundary"]] if phase=="prefix" else record["output_names"]
    if list(data)!=expected:raise ValueError("partition output names mismatch")
    _save(out/"tensors.npz",data)
    row={"schema":"godrender.onnx-shard-result.v1","partition_sha256":digest(record),"phase":phase,
         "graph_sha256":record["files"][phase+".onnx"],"input_sha256":record["files"]["inputs.npz"],
         "upstream_sha256":parent["tensor_sha256"] if parent else None,"tensor_sha256":file_sha(out/"tensors.npz"),
         "worker":measure(out,run_id=run_id,attempt=attempt,commit=commit,job=job,slot=phase)}
    _json(out/"receipt.json",row);return row
def validate_result(directory,record,phase,*,run_id,attempt,commit):
    root=Path(directory);row=json.loads(_safe(root/"receipt.json").read_text())
    if (row.get("schema")!="godrender.onnx-shard-result.v1" or row.get("phase")!=phase
        or row.get("partition_sha256")!=digest(record) or row.get("graph_sha256")!=record["files"][phase+".onnx"]
        or row.get("input_sha256")!=record["files"]["inputs.npz"] or row.get("tensor_sha256")!=file_sha(_safe(root/"tensors.npz"))):raise ValueError("partition receipt mismatch")
    verify(row["worker"],run_id=run_id,attempt=attempt,commit=commit)
    if row["worker"]["slot"]!=phase:raise ValueError("worker slot mismatch")
    _load(root/"tensors.npz");return row
def compare(bundle,prefix,suffix,*,run_id,attempt,commit,atol=1e-6,rtol=1e-6):
    import numpy as np
    record=manifest(bundle)
    a=validate_result(prefix,record,"prefix",run_id=run_id,attempt=attempt,commit=commit)
    b=validate_result(suffix,record,"suffix",run_id=run_id,attempt=attempt,commit=commit)
    if b["upstream_sha256"]!=a["tensor_sha256"] or a["worker"]["job"]==b["worker"]["job"]:raise ValueError("separate worker and exact upstream binding required")
    expected=_load(Path(bundle)/"baseline.npz");actual=_load(Path(suffix)/"tensors.npz")
    if set(expected)!=set(actual):raise ValueError("partition output coverage mismatch")
    differences={}
    for key,truth in expected.items():
        v=actual[key]
        if v.shape!=truth.shape or v.dtype!=truth.dtype or not np.allclose(v,truth,atol=atol,rtol=rtol):raise ValueError("partition numeric equivalence failed")
        differences[key]=float(np.max(np.abs(v.astype("float64")-truth.astype("float64"))))
    return {"schema":"godrender.onnx-partition-proof.v1","partition_sha256":digest(record),"model_sha256":record["model_sha256"],"run_id":run_id,"attempt":attempt,"commit":commit,"separate_jobs":True,"numeric_equivalence":True,"max_abs_difference":differences,"atol":atol,"rtol":rtol,"production_authorized":False}
def compatibility(root=ROOT):
    base=Path(root)/"general/reusable/intelligence"
    rows=[]
    for record in json.loads((base/"MODEL_REGISTRY.json").read_text())["models"]:
        runtime=record.get("runtime")
        rows.append({"id":record["id"],"runtime":runtime,"status":"requires_exact_graph_and_equivalence_proof" if runtime=="onnxruntime" else "not_onnx","execution":"whole_model","partition_authorized":False})
    for record in json.loads((base/"SPECIALIST_REGISTRY.json").read_text())["providers"]:
        rows.append({"id":record["id"],"revision":record["revision"],"status":"provider_specific_partition_unverified","execution":"whole_model","partition_authorized":False})
    return {"schema":"godrender.partition-compatibility.v1","providers":rows,"automatic_partitioning":False,"reason":"No production model has a verified exact graph, shard boundary, runtime and representative cross-worker equivalence proof."}
