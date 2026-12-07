from common import *
import cv2,numpy as np,torch
from spandrel import ModelLoader
r={"status":"started","production_authority":"none","device":"cpu","results":[]}
def main():
    torch.set_num_threads(4);torch.set_num_interop_threads(1);cv2.setNumThreads(4)
    assert torch.version.cuda is None
    src=Path("source-input/generated.png")
    if sha(src)!="f59faff12ba78d9488e6aaae273cc407d965ef9872e40640935cb88a5d1d4b65":raise RuntimeError("Input hash mismatch")
    img=cv2.imread(str(src));assert img.shape==(512,512,3)
    url="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth"
    weight=Path("realesrgan.pth");start=time.monotonic()
    run(["curl","--fail","--location","--retry","2","--max-time","180",url,"-o",weight])
    if not 50_000_000<weight.stat().st_size<100_000_000:raise RuntimeError("Unexpected weight size")
    r.update(model="RealESRGAN_x4plus",model_source=url,model_sha256=sha(weight),model_bytes=weight.stat().st_size,download_seconds=time.monotonic()-start,source_sha256=sha(src));save(r)
    start=time.monotonic()
    model=ModelLoader(device="cpu").load_from_file(weight).eval()
    if model.scale!=4:raise RuntimeError("Wrong scale")
    r["load_seconds"]=time.monotonic()-start;save(r)
    def neural(im,tile=128,halo=32):
        h,w=im.shape[:2];out=np.empty((h*4,w*4,3),np.uint8)
        with torch.inference_mode():
            for y in range(0,h,tile):
                for x in range(0,w,tile):
                    y1,x1=min(y+tile,h),min(x+tile,w)
                    a,b=max(0,y-halo),max(0,x-halo);c,d=min(h,y1+halo),min(w,x1+halo)
                    p=im[a:c,b:d]
                    t=torch.from_numpy(np.ascontiguousarray(p[:,:,::-1].transpose(2,0,1)[None])).float()/255
                    z=model(t).cpu().numpy()[0].transpose(1,2,0)[:,:,::-1]
                    if z.shape!=((c-a)*4,(d-b)*4,3) or not np.isfinite(z).all():raise RuntimeError("Bad upscale")
                    out[y*4:y1*4,x*4:x1*4]=np.rint(z[(y-a)*4:(y1-a)*4,(x-b)*4:(x1-b)*4].clip(0,1)*255).astype(np.uint8)
        return out
    for name,im in [("heldout-128",cv2.resize(img,(128,128),interpolation=cv2.INTER_AREA)),("full-512",img)]:
        h,w=im.shape[:2];start=time.monotonic()
        up=neural(im);dt=time.monotonic()-start
        start=time.monotonic();bic=cv2.resize(im,(w*4,h*4),interpolation=cv2.INTER_CUBIC);bt=time.monotonic()-start
        if np.array_equal(up,bic):raise RuntimeError("Neural upscale matches control exactly")
        for label,a in [("neural",up),("bicubic",bic)]:
            if not cv2.imwrite(str(OUT/f"{name}-{label}.png"),a):raise RuntimeError("Write failure")
        result={"case":name,"input_size":[w,h],"output_size":[w*4,h*4],"neural_seconds":dt,"bicubic_seconds":bt,"neural_sha256":sha(OUT/f"{name}-neural.png"),"tile":128,"halo":32}
        if name=="heldout-128":
            for label,a in [("neural",up),("bicubic",bic)]:
                mse=float(np.mean((a.astype(np.float32)-img)**2));result[label+"_psnr_db"]=float(10*np.log10(255**2/max(mse,1e-12)))
        else:
            # Full-resolution center crop and downscaled overview for visual comparison.
            cv2.imwrite(str(OUT/"full-center-comparison.png"),cv2.hconcat([bic[768:1280,768:1280],up[768:1280,768:1280]]))
        r["results"].append(result);save(r);print(json.dumps(result),flush=True)
    r["status"]="technical_pass";save(r);print(json.dumps(r,indent=2))
if __name__=="__main__":guarded(r,main)
