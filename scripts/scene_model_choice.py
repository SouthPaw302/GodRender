"""Pinned Qwen CPU inference for bounded, authorized scene candidate ranking."""
import json
from general.reusable.tools.scene_planner import profile
class QwenChooser:
    def __init__(self):
        import torch
        from transformers import AutoModelForCausalLM,AutoTokenizer
        p=profile();torch.set_num_threads(4)
        self.torch=torch
        self.tokenizer=AutoTokenizer.from_pretrained(p["model"],revision=p["revision"],trust_remote_code=False)
        self.model=AutoModelForCausalLM.from_pretrained(p["model"],revision=p["revision"],trust_remote_code=False,use_safetensors=True).eval()
    def __call__(self,request):
        candidates=list(request["options"])
        message="Select the most appropriate authorized environmental motion profile for this shot. Preserve original artwork and protected geometry. Answer with only the option letter.\n"+json.dumps(request)
        prompt=self.tokenizer.apply_chat_template([{"role":"user","content":message}],tokenize=False,add_generation_prompt=True)
        inputs=self.tokenizer(prompt,return_tensors="pt",add_special_tokens=False)
        with self.torch.inference_mode():logits=self.model(**inputs).logits[0,-1]
        scores={}
        for letter in candidates:
            token=self.tokenizer.encode(letter,add_special_tokens=False)
            if len(token)!=1:raise RuntimeError("candidate letter not a single token")
            scores[letter]=float(logits[token[0]])
        return max(scores,key=scores.get)
