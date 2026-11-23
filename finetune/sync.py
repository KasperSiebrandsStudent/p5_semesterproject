"""Export the trained adapter and publish it to Jenkins' Ollama instance."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from config import load_yaml
from finetune.common import TOOLS, load_config, messages, path
from finetune.evaluate import score
from models.tool import LLM_ANSWER, SEARCH_DB

REGISTRY = "https://registry.ollama.ai/v2/library/functiongemma"
BASE_TAG = "270m-it-fp16"
BASE_DIGEST_PREFIX = "a34dfb3d50e6"

CHECKS = [
    ("What's airing on ARD at 20:15?", SEARCH_DB, {"source": "ard", "live": "20:15"}),
    ("Hvad sender Das Erste i aften?", SEARCH_DB, {"channel": "Das Erste", "live": "tonight"}),
    ("Find something from ARD with German audio, 30 minutes max.", SEARCH_DB,
     {"source": "ard", "audio_language": "de", "max_duration_minutes": 30}),
    ("Busco el programa anomenat La Riera", SEARCH_DB, {"title": "La Riera"}),
    ("Wie geht es dir?", LLM_ANSWER, {}),
    ("Hvorfor er nummer 3 på listen ikke den første?", LLM_ANSWER, {}),
]


def sha256(file):
    with file.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def stock_model(output_dir):
    """Get the verified full-precision Ollama base weights."""
    cached = output_dir / f"functiongemma-{BASE_TAG}-{BASE_DIGEST_PREFIX}.gguf"
    prefix = "sha256:" + BASE_DIGEST_PREFIX
    if cached.is_file() and sha256(cached).startswith(prefix):
        return cached

    with httpx.Client(timeout=120, follow_redirects=True) as registry:
        response = registry.get(f"{REGISTRY}/manifests/{BASE_TAG}")
        response.raise_for_status()
        digest, = (layer["digest"] for layer in response.json()["layers"]
                   if layer["mediaType"] == "application/vnd.ollama.image.model")
        if not digest.startswith(prefix):
            raise RuntimeError(f"Ollama's base model changed ({digest}).")
        with TemporaryDirectory(dir=output_dir) as work:
            download = Path(work) / "base.gguf"
            print(f"Downloading Ollama's {BASE_TAG} checkpoint...", flush=True)
            with registry.stream("GET", f"{REGISTRY}/blobs/{digest}") as response:
                response.raise_for_status()
                with download.open("wb") as stream:
                    for chunk in response.iter_bytes():
                        stream.write(chunk)
            if sha256(download) != digest:
                raise RuntimeError("Downloaded base model does not match its manifest.")
            download.replace(cached)
    return cached


def restore_tokenizer(merged, model, tokenizer_file, llama_cpp):
    """Restore the training tokenizer's BPE merges and keep argument delimiters visible."""
    import_path = sys.path.copy()
    sys.path.insert(0, str(llama_cpp / "gguf-py"))
    try:
        import gguf
        from gguf.scripts.gguf_new_metadata import MetadataDetails, copy_with_new_metadata
    finally:
        sys.path[:] = import_path

    tokenizer = json.loads(tokenizer_file.read_text(encoding="utf-8"))["model"]
    reader = gguf.GGUFReader(merged)
    keys = gguf.Keys.Tokenizer
    tokens = reader.fields[keys.LIST].contents()
    vocab = tokenizer["vocab"]
    if tokenizer["type"] != "BPE" or any(
        not 0 <= index < len(tokens) or tokens[index] != token for token, index in vocab.items()
    ):
        del reader  # Release the memory-mapped file before Windows cleans up the temporary directory.
        raise ValueError("Training tokenizer IDs do not match the GGUF vocabulary.")

    types = reader.fields[keys.TOKEN_TYPE].contents()
    # Ollama's parser needs <escape> to distinguish strings such as 20:15 from numbers.
    types[vocab["<escape>"]] = gguf.TokenType.USER_DEFINED
    value_type = gguf.GGUFValueType
    metadata = {
        keys.MODEL: MetadataDetails(value_type.STRING, "gpt2"),
        # This llama.cpp tokenizer preset applies the same space-to-▁ BPE
        # normalization as FunctionGemma. The model architecture stays Gemma 3.
        keys.PRE: MetadataDetails(value_type.STRING, "gemma4"),
        keys.TOKEN_TYPE: MetadataDetails(value_type.ARRAY, types, sub_type=value_type.INT32),
        keys.EOM_ID: MetadataDetails(value_type.UINT32, vocab["<start_function_response>"]),
        keys.EOT_ID: MetadataDetails(value_type.UINT32, vocab["<end_of_turn>"]),
    }
    writer = gguf.GGUFWriter(
        model, reader.fields[gguf.Keys.General.ARCHITECTURE].contents(), endianess=reader.endianess,
    )
    writer.add_token_merges([" ".join(pair) if isinstance(pair, list) else pair for pair in tokenizer["merges"]])
    copy_with_new_metadata(reader, writer, metadata, [keys.SCORES, keys.MERGES])


def package(config, converter, exporter, work):
    output_dir = path(config["output_dir"])
    adapter = output_dir / "adapter"
    base_config = output_dir / "base_config"
    if not all(file.is_file() for file in (
        adapter / "adapter_config.json", adapter / "adapter_model.safetensors", base_config / "config.json",
    )):
        raise SystemExit("Run python -m finetune.train first.")
    adapter_config = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
    if (adapter_config.get("base_model_name_or_path"), adapter_config.get("revision")) != (
        config["base_model"], config["base_revision"],
    ):
        raise SystemExit("The adapter was trained on a different base revision. Train again.")

    tokenizer = base_config / "tokenizer.json"
    if not tokenizer.is_file():
        from huggingface_hub import hf_hub_download

        tokenizer = Path(hf_hub_download(config["base_model"], "tokenizer.json", revision=config["base_revision"]))

    base = stock_model(output_dir)
    gguf_adapter, merged = work / "adapter.gguf", work / "merged.gguf"
    subprocess.run([
        sys.executable, str(converter), "--base", str(base_config), "--outtype", "f32",
        "--outfile", str(gguf_adapter), str(adapter),
    ], check=True)
    subprocess.run([
        exporter, "--model", str(base), "--lora", str(gguf_adapter), "--output", str(merged),
    ], check=True)
    model = work / "functiongemma.gguf"
    print("Restoring the training tokenizer in the merged GGUF...", flush=True)
    restore_tokenizer(merged, model, tokenizer, converter.parent)
    return model


def publish(client, model, name, num_predict):
    digest = sha256(model)
    blob = f"/api/blobs/{digest}"
    response = client.head(blob)
    if response.status_code == 404:
        with model.open("rb") as stream:
            client.post(blob, content=stream, headers={"Content-Length": str(model.stat().st_size)}).raise_for_status()
    else:
        response.raise_for_status()

    candidate = f"{name.split(':', 1)[0]}:check-{uuid4().hex[:12]}"
    try:
        response = client.post("/api/create", json={
            "model": candidate, "files": {model.name: digest}, "stream": False,
            "renderer": "functiongemma", "parser": "functiongemma",
        })
        response.raise_for_status()
        if response.json().get("status") != "success":
            raise RuntimeError(f"Ollama did not create the candidate: {response.text}")

        passed = True
        for question, tool, arguments in CHECKS:
            response = client.post("/api/chat", json={
                "model": candidate, "messages": messages(question), "tools": TOOLS, "stream": False,
                "options": {"temperature": 0, "num_predict": num_predict},
            })
            response.raise_for_status()
            result = response.json()
            message = result["message"]
            calls = message.get("tool_calls") or []
            got = calls[0]["function"] if len(calls) == 1 else None
            exact = score({"name": tool, "arguments": arguments}, got)["exact"]
            passed &= exact
            print(f"{'OK' if exact else 'FAIL'} {ascii(question)} -> {ascii(got)}")
            if not exact:
                print(f"  calls={ascii(calls)}, content={ascii((message.get('content') or '')[:240])}, "
                      f"stop={result.get('done_reason')}, tokens={result.get('eval_count')}")
        if not passed:
            raise SystemExit("Router failed the Ollama smoke checks. Review its calls above.")

        client.post("/api/copy", json={"source": candidate, "destination": name}).raise_for_status()
    finally:
        try:
            response = client.request("DELETE", "/api/delete", json={"model": candidate})
            if response.status_code != 404:
                response.raise_for_status()
        except httpx.HTTPError as error:
            print(f"Could not clean up candidate {candidate}: {error}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llama-cpp", type=Path, required=True, help="llama.cpp source checkout")
    args = parser.parse_args()
    converter = (args.llama_cpp / "convert_lora_to_gguf.py").resolve()
    exporter = shutil.which("llama-export-lora")
    if not converter.is_file() or not exporter:
        parser.error("Use the documented llama.cpp checkout and add llama-export-lora to PATH.")

    config = load_config()
    decision = load_yaml("decision.yaml")
    host = os.getenv("OLLAMA_HOST") or load_yaml("llm.yaml")["host"]
    with TemporaryDirectory() as work:
        model = package(config, converter, exporter, Path(work))
        with httpx.Client(base_url=host, timeout=1800) as client:
            publish(client, model, decision["model"], decision["num_predict"])
    print(f"Published {decision['model']} to {host}. Restart the chat if it started with the fallback model.")


if __name__ == "__main__":
    main()
