"""Upload and activate the fine-tuned router on its configured GPU backend.

    python -m finetune.sync                                  # finetune/output/merged -> functiongemma-p5:latest
    python -m finetune.sync --model-dir path/to/merged --name functiongemma-p5:v2
    python -m finetune.sync --gguf model.gguf                # legacy experimental Ollama path
    python -m finetune.sync --check                          # only test the model that is there

Run it from a machine that reaches the cluster (school network or VPN). By
default the checkpoint blobs are uploaded to Ollama's model volume, then the
CUDA Transformers service loads the original HF checkpoint and tokenizer from
that shared volume. This avoids Ollama's unsupported MLX safetensors importer
and the current GGUF tokenizer mismatch.

After upload the model is asked a few questions. A model is ready only if it
answers with the calls the chat needs; GGUF import success alone is not enough.
"""

import argparse
import hashlib
import os
from pathlib import Path

import httpx

from config import load_yaml
from finetune.common import FINETUNED_PROMPT, TOOLS, load_config, path

# The merged checkpoint includes the unchanged HF tokenizer because inference
# must use the same token IDs as training. tokenizer.model is a legacy file and
# is deliberately excluded; AutoTokenizer uses tokenizer.json for this model.
MODEL_FILES = ("*.safetensors", "config.json", "generation_config.json", "tokenizer.json",
               "tokenizer_config.json", "chat_template.jinja", "special_tokens_map.json", "added_tokens.json")

CHECKS = [
    ("what is on ARD at 20:00?", "search_db", {"live": "20:00"}),
    ("jeg vil se noget fra ARD kl. 20.00", "search_db", {"live": "20:00"}),
    ("I want to watch Titanic", "search_db", {"title": "Titanic"}),
    ("hi", "llm_answer", {}),
]


def default_host():
    return os.getenv("OLLAMA_HOST") or load_yaml("llm.yaml")["host"]


def sha256(file):
    digest = hashlib.sha256()
    with open(file, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def upload(client, file):
    """Upload one file to the blob store unless the server has it; returns its digest."""
    digest = sha256(file)
    if client.head(f"/api/blobs/{digest}").status_code == 200:
        print(f"  {file.name}: already on the server", flush=True)
        return digest

    def chunks():
        with open(file, "rb") as stream:
            yield from iter(lambda: stream.read(1 << 20), b"")

    response = client.post(f"/api/blobs/{digest}", content=chunks())
    response.raise_for_status()
    print(f"  {file.name}: uploaded ({file.stat().st_size / 1e6:.0f} MB)", flush=True)
    return digest


def check(client, name):
    """Ask the model as the chat does; True when every check gives the expected call."""
    response = client.post("/api/show", json={"model": name})
    response.raise_for_status()
    show = response.json()
    modelfile = show.get("modelfile", "")
    ok = "RENDERER functiongemma" in modelfile and "PARSER functiongemma" in modelfile
    print(f"renderer and parser functiongemma: {'yes' if ok else 'NO'}; capabilities: {show.get('capabilities')}")
    for question, tool, expected in CHECKS:
        print(f"  checking {ascii(question)}", flush=True)
        response = client.post("/api/chat", json={
            "model": name, "stream": False, "tools": TOOLS,
            "messages": [{"role": "developer", "content": FINETUNED_PROMPT},
                         {"role": "user", "content": question}],
            "options": {"temperature": 0, "num_predict": 96},
        })
        if response.is_error:
            raise RuntimeError(
                f"/api/chat returned HTTP {response.status_code}: {response.text[:2000]}"
            )
        response = response.json()
        calls = response.get("message", {}).get("tool_calls") or []
        got_tool = calls[0]["function"]["name"] if calls else None
        got_args = calls[0]["function"].get("arguments") or {} if calls else {}
        right = got_tool == tool and all(
            str(got_args.get(k, "")).strip().casefold() == str(v).casefold() for k, v in expected.items()
        )
        ok = ok and right
        detail = "" if right else f"; content={ascii(response.get('message', {}).get('content', '')[:240])}"
        print(f"  {'ok ' if right else 'BAD'} {ascii(question)} -> {got_tool} {ascii(got_args)}{detail}")
    return ok


def main():
    config = load_config()
    parser = argparse.ArgumentParser(description="Upload and activate the trained FunctionGemma router.")
    parser.add_argument("--model-dir", default=str(path(config["output_dir"]) / "merged"))
    parser.add_argument("--gguf", help="upload this GGUF file instead of the safetensors in --model-dir")
    parser.add_argument("--name", default=config["router_model"])
    parser.add_argument("--host", default=default_host())
    parser.add_argument("--quantize", help="let Ollama quantize, e.g. q8_0 (default: keep bfloat16)")
    parser.add_argument("--check", action="store_true", help="only check the model on the server")
    args = parser.parse_args()

    decision_config = load_yaml("decision.yaml")
    backend = decision_config.get("backend", "ollama")
    transformer_host = decision_config.get("transformer_host", "http://127.0.0.1:11435").rstrip("/")
    client = httpx.Client(base_url=args.host.rstrip("/"), timeout=httpx.Timeout(30, read=1800, write=1800))
    print(f"Ollama server: {args.host} (version {client.get('/api/version').json().get('version')})")
    transformer = httpx.Client(
        base_url=transformer_host,
        timeout=httpx.Timeout(30, read=1800, write=1800),
    )
    use_transformers = backend == "transformers" and not args.gguf
    active_client = transformer if use_transformers else client
    created = False

    if not args.check:
        if args.gguf:
            files = [Path(args.gguf)]
        else:
            model_dir = Path(args.model_dir)
            files = sorted({f for pattern in MODEL_FILES for f in model_dir.glob(pattern)})
            if not any(f.suffix == ".safetensors" for f in files):
                raise SystemExit(f"No .safetensors in {model_dir}; train first (python -m finetune.train).")
            if use_transformers and not any(f.name == "chat_template.jinja" for f in files):
                raise SystemExit(
                    f"FunctionGemma chat template is missing from {model_dir}; "
                    "ensure the merged checkpoint includes the original template before syncing."
                )
        print(f"Uploading {len(files)} files...")
        blobs = {f.name: upload(client, f) for f in files}

        if use_transformers:
            print(f"Loading {args.name} on the CUDA service at {transformer_host}...", flush=True)
            try:
                response = transformer.post("/load", json={"model": args.name, "files": blobs})
                response.raise_for_status()
            except httpx.HTTPError as error:
                raise SystemExit(
                    f"Could not load the checkpoint on the CUDA service at {transformer_host}: {error}.\n"
                    "Start the FunctionGemma CUDA service from the Jenkins 'Load models' stage, "
                    "then run python -m finetune.sync again."
                ) from error
            print(f"Loaded: {response.json()}")
        else:
            request = {
                "model": args.name, "files": blobs, "stream": False,
                "renderer": "functiongemma", "parser": "functiongemma",
                "parameters": {"top_k": 64, "top_p": 0.95},
            }
            if args.quantize:
                request["quantize"] = args.quantize
            print(f"Creating {args.name} on Ollama...", flush=True)
            response = client.post("/api/create", json=request)
            if response.status_code != 200:
                raise SystemExit(
                    f"Ollama could not create the model: {response.status_code} {response.text[:500]}\n"
                    "The GGUF/Ollama path is experimental for FunctionGemma. Use backend: transformers "
                    "to run the merged HF model with its original tokenizer on CUDA."
                )
            print(f"Created: {response.json()}")
        created = True

    try:
        valid = check(active_client, args.name)
    except Exception as error:
        if not created:
            raise
        # Keep a loaded CUDA checkpoint available for diagnosis/retry. In
        # particular, a failed /unload request must never hide the inference
        # error that caused the smoke check to fail.
        if use_transformers:
            raise SystemExit(
                f"The checkpoint loaded on CUDA, but its smoke check failed: "
                f"{type(error).__name__}: {error}. The model remains loaded. "
                "Inspect `docker logs ebu-functiongemma-router` on GPU Worker 3, "
                "then retry with `python -m finetune.sync --check`."
            ) from error
        try:
            response = client.request("DELETE", "/api/delete", json={"model": args.name})
            cleanup = "removed the failed model" if response.is_success else "could not remove the failed model"
        except httpx.HTTPError as cleanup_error:
            cleanup = f"cleanup also failed ({type(cleanup_error).__name__}: {cleanup_error})"
        raise SystemExit(f"Smoke checks errored ({type(error).__name__}: {error}); {cleanup}.") from error

    if not valid:
        # Do not leave a newly imported but nonworking model active in the chat.
        if not created:
            raise SystemExit("The model on the server does not give the expected calls (see above).")
        response = (
            transformer.post("/unload") if use_transformers
            else client.request("DELETE", "/api/delete", json={"model": args.name})
        )
        if response.is_success:
            cleanup = "Removed the failed model; the chat will use fallback_model."
        else:
            cleanup = f"Could not remove the failed model ({response.status_code}); remove it manually."
        raise SystemExit(
            "The model on the server does not give the expected calls (see above). "
            f"{cleanup} This backend/model combination did not pass tool-call validation."
        )
    backend_name = "CUDA Transformers" if use_transformers else "Ollama"
    print(f"\n{args.name} is ready on {backend_name}. The chat uses it from its next start (config/decision.yaml).")


if __name__ == "__main__":
    main()
