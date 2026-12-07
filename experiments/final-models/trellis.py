from common import *
r={"status":"blocked_hardware","production_authority":"none","model":"microsoft/TRELLIS.2","required_gpu_vram_gib":24,"source":"https://github.com/microsoft/TRELLIS.2#prerequisites","generation_attempted":False,"sample_generated":False,"reason":"Official generation requires NVIDIA CUDA GPU; CPU voxel conversion is not neural generation. No verified x86 CPU-only port selected."}
p=shutil.which("nvidia-smi")
r["nvidia_smi_present"]=bool(p)
if p:
    q=subprocess.run([p,"--query-gpu=name,memory.total","--format=csv,noheader"],capture_output=True,text=True)
    r["gpu_query"]=q.stdout
    r["gpu_query_exit"]=q.returncode
    if q.returncode==0 and q.stdout.strip():r["status"]="review_detected_gpu"
save(r)
print(json.dumps(r,indent=2))
