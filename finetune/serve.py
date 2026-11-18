"""CUDA inference service for the fine-tuned FunctionGemma HF checkpoint.

The tokenizer and chat_template.jinja come unchanged from
google/functiongemma-270m-it. Only the model weights are fine-tuned. This
service avoids converting the model to GGUF, which changes how FunctionGemma's
BPE tokenizer is interpreted by the current Ollama runner.
"""

import json
import os
import re
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import torch
from fastapi import FastAPI, HTTPException
from transformers import AutoModelForCausalLM, AutoTokenizer

from finetune.common import parse_call


MODEL_STORE = Path(os.getenv("FUNCTIONGEMMA_MODEL_STORE", "/models"))
BLOB_DIR = Path(os.getenv("OLLAMA_BLOB_DIR", "/ollama-models/models/blobs"))
ACTIVE_FILE = MODEL_STORE / "active.json"
SAFE_FILES = {
    "config.json", "generation_config.json", "model.safetensors", "tokenizer.json",
    "tokenizer_config.json", "chat_template.jinja", "special_tokens_map.json", "added_tokens.json",
}
_lock = threading.RLock()
_model = None
_tokenizer = None
_model_name = None
_device = None

app = FastAPI(title="FunctionGemma CUDA router")


def _load_checkpoint(model_dir):
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable; refusing to load FunctionGemma on CPU.")
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    if not tokenizer.chat_template:
        raise ValueError(
            "The FunctionGemma checkpoint has no chat template. "
            "Include its original chat_template.jinja when syncing the model."
        )
    model = AutoModelForCausalLM.from_pretrained(
        model_dir,
        torch_dtype=dtype,
        low_cpu_mem_usage=True,
        attn_implementation="eager",
        local_files_only=True,
    )
    model.to("cuda")
    model.eval()
    model.config.use_cache = True
    return tokenizer, model, f"cuda ({dtype})"


def _activate(model_dir, name):
    global _model, _tokenizer, _model_name, _device
    with _lock:
        tokenizer, model, device = _load_checkpoint(model_dir)
        old_model = _model
        _model, _tokenizer, _model_name, _device = model, tokenizer, name, device
        del old_model
        torch.cuda.empty_cache()


def _restore_active():
    if not ACTIVE_FILE.is_file():
        return
    try:
        active = json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))
        model_dir = MODEL_STORE / active["directory"]
        if model_dir.is_dir():
            _activate(model_dir, active["model"])
            print(f"Loaded {_model_name} on {_device} from {model_dir}", flush=True)
    except Exception as error:
        print(f"Could not restore FunctionGemma checkpoint: {error}", flush=True)


@app.on_event("startup")
def startup():
    MODEL_STORE.mkdir(parents=True, exist_ok=True)
    _restore_active()


@app.get("/health")
def health():
    return {"loaded": _model is not None, "model": _model_name, "device": _device}


@app.post("/load")
def load_model(body: dict):
    """Load files already uploaded to Ollama's content-addressed blob store."""
    global _model, _tokenizer, _model_name, _device
    name = str(body.get("model", "functiongemma-p5:latest"))
    files = body.get("files")
    if not isinstance(files, dict) or "model.safetensors" not in files or "config.json" not in files:
        raise HTTPException(400, "files must include model.safetensors and config.json")

    digest = str(files["model.safetensors"])
    match = re.fullmatch(r"sha256:([0-9a-f]{64})", digest)
    if not match:
        raise HTTPException(400, "Invalid model.safetensors digest")
    version = match.group(1)[:20]
    target = MODEL_STORE / version

    MODEL_STORE.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".staging-", dir=MODEL_STORE))
    try:
        for filename, file_digest in files.items():
            if filename not in SAFE_FILES:
                raise HTTPException(400, f"Unsupported model file: {filename}")
            parsed = re.fullmatch(r"sha256:([0-9a-f]{64})", str(file_digest))
            if not parsed:
                raise HTTPException(400, f"Invalid digest for {filename}")
            blob = BLOB_DIR / f"sha256-{parsed.group(1)}"
            if not blob.is_file():
                raise HTTPException(404, f"Uploaded blob missing for {filename}")
            shutil.copyfile(blob, stage / filename)

        tokenizer, model, device = _load_checkpoint(stage)
        if target.exists():
            shutil.rmtree(target)
        os.replace(stage, target)

        with _lock:
            old_model = _model
            _model, _tokenizer, _model_name, _device = model, tokenizer, name, device
            del old_model
            torch.cuda.empty_cache()

        manifest = {"model": name, "directory": version}
        ACTIVE_FILE.write_text(json.dumps(manifest), encoding="utf-8")
        print(f"Loaded {name} on {_device} ({version})", flush=True)
        return {"status": "loaded", **manifest, "device": _device}
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(500, f"Could not load FunctionGemma: {error}") from error
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


@app.post("/unload")
def unload_model():
    global _model, _tokenizer, _model_name, _device
    with _lock:
        old_model = _model
        _model = _tokenizer = _model_name = _device = None
        del old_model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    ACTIVE_FILE.unlink(missing_ok=True)
    return {"status": "unloaded"}


@app.post("/api/show")
def show_model(body: dict):
    if _model is None or body.get("model") != _model_name:
        raise HTTPException(404, "model not loaded")
    return {
        "model": _model_name,
        "modelfile": "RENDERER functiongemma\nPARSER functiongemma",
        "capabilities": ["completion", "tools"],
    }


@app.post("/api/chat")
def chat(body: dict):
    if _model is None or _tokenizer is None:
        raise HTTPException(503, "FunctionGemma is not loaded")
    if body.get("model") != _model_name:
        raise HTTPException(404, "model not loaded")

    messages = body.get("messages") or []
    tools = body.get("tools") or None
    options = body.get("options") or {}
    max_new_tokens = max(1, min(int(options.get("num_predict", 96)), 512))
    with _lock, torch.inference_mode():
        inputs = _tokenizer.apply_chat_template(
            messages,
            tools=tools,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt",
        )
        inputs = {key: value.to("cuda") for key, value in inputs.items()}
        prompt_length = inputs["input_ids"].shape[-1]
        generated = _model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            use_cache=True,
        )
        raw = _tokenizer.decode(generated[0, prompt_length:], skip_special_tokens=False)

    call = parse_call(raw)
    tool_calls = []
    content = raw
    if call:
        content = ""
        tool_calls = [{
            "id": "call_functiongemma",
            "function": {"name": call["name"], "arguments": call.get("arguments") or {}},
        }]

    return {
        "model": _model_name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "message": {"role": "assistant", "content": content, "tool_calls": tool_calls},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": int(prompt_length),
        "eval_count": int(generated.shape[-1] - prompt_length),
    }
