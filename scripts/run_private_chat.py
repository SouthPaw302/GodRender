"""Run a single encrypted general-chat request on the GodRender runner."""
import os
from pathlib import Path
import sys
from uuid import UUID

from chat_runner import MODEL, REVISION, seal, unseal


def generate(messages):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(MODEL, revision=REVISION, trust_remote_code=False,
                                               use_safetensors=True).eval()
    prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(prompt, return_tensors="pt", add_special_tokens=False)
    length = inputs["input_ids"].shape[-1]
    with torch.inference_mode():
        answer = model.generate(**inputs, max_new_tokens=512, do_sample=False)
    return tokenizer.decode(answer[0, length:], skip_special_tokens=True).strip()


def main(output):
    request_id = os.environ["GODRENDER_CHAT_REQUEST"]
    packet = os.environ["GODRENDER_CHAT_PACKET"]
    if str(UUID(request_id)) != request_id or len(packet) > 60000:
        raise ValueError("Invalid request")
    messages = unseal(packet, request_id, "request")
    if not isinstance(messages, list) or not 2 <= len(messages) <= 18 or any(
        not isinstance(message, dict) or message.get("role") not in {"system", "user", "assistant"}
        or not isinstance(message.get("content"), str) for message in messages
    ) or sum(len(message["content"]) for message in messages) > 7100:
        raise ValueError("Invalid chat context")
    reply = generate(messages)
    if not reply or len(reply) > 16000:
        raise ValueError("Invalid chat reply")
    Path(output).write_text(seal(reply, request_id, "reply"), encoding="ascii")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Private chat runner could not complete the request.")
