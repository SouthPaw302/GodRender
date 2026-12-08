"""Small deterministic synthetic ONNX proof; no models, video, or media downloaded."""
import argparse,json,os
from pathlib import Path
from general.reusable.tools import partition_runtime as p
def main():
    parser=argparse.ArgumentParser();parser.add_argument("phase",choices=["prepare","prefix","suffix","compare"]);parser.add_argument("--bundle",type=Path,required=True);parser.add_argument("--prefix",type=Path);parser.add_argument("--suffix",type=Path);parser.add_argument("--out",type=Path)
    a=parser.parse_args()
    if a.phase=="prepare":
        import onnx,numpy as np,tempfile
        from onnx import helper,TensorProto,numpy_helper
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);x=helper.make_tensor_value_info("x",TensorProto.FLOAT,[2,4]);y=helper.make_tensor_value_info("y",TensorProto.FLOAT,[2,3])
            w=numpy_helper.from_array(np.arange(12,dtype=np.float32).reshape(4,3)/8,"w");b=numpy_helper.from_array(np.array([.1,-.2,.3],np.float32),"b")
            graph=helper.make_graph([helper.make_node("MatMul",["x","w"],["hidden"]),helper.make_node("Add",["hidden","b"],["pre"]),helper.make_node("Relu",["pre"],["y"])],"partition-fixture",[x],[y],[w,b])
            model=helper.make_model(graph,opset_imports=[helper.make_opsetid("",17)],ir_version=9)
            onnx.save(model,str(root/"model.onnx"));np.savez(root/"inputs.npz",x=np.arange(8,dtype=np.float32).reshape(2,4)/4-1)
            result=p.prepare(root/"model.onnx",p.file_sha(root/"model.onnx"),"hidden",root/"inputs.npz",a.bundle)
    else:
        binding={"run_id":int(os.environ["GITHUB_RUN_ID"]),"attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),"commit":os.environ["GITHUB_SHA"]}
        if a.phase=="compare":
            result=p.compare(a.bundle,a.prefix,a.suffix,**binding);a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(result,indent=2)+"\n")
        else:result=p.worker(a.bundle,a.phase,a.out,upstream=a.prefix,job=os.environ["GITHUB_JOB"],**binding)
    print(json.dumps(result,indent=2))
if __name__=="__main__":main()
