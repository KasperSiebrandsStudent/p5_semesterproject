"""Verify that Ollama has placed the expected models on a GPU."""

import argparse
import json
from urllib.request import Request, urlopen


class OllamaGpuError(RuntimeError):
    """Ollama inference cannot be verified as GPU-backed."""


def _request(host, path, *, payload=None, timeout=5):
    if "://" not in host:
        host = f"http://{host}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(f"{host.rstrip('/')}{path}", data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except (OSError, ValueError) as error:
        raise OllamaGpuError(f"Could not verify Ollama GPU placement at {host} ({path}): {error}") from error


def _tag(model):
    return model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"


def check_gpu(host, models, *, require_loaded=False):
    """Reject loaded CPU-only models. Idle models may be evicted between calls."""
    status = _request(host, "/api/ps")
    if not isinstance(status, dict) or not isinstance(status.get("models"), list):
        raise OllamaGpuError(f"Ollama at {host} returned an invalid /api/ps response.")
    loaded = {}
    for entry in status["models"]:
        name = (entry.get("model") or entry.get("name")) if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name:
            raise OllamaGpuError(f"Ollama at {host} returned an invalid model in /api/ps.")
        loaded[_tag(name)] = entry
    for model in sorted(set(models)):
        if (entry := loaded.get(_tag(model))) is None:
            if require_loaded:
                raise OllamaGpuError(f"Ollama at {host} did not load {model!r} for the GPU check.")
            continue
        vram = entry.get("size_vram")
        if type(vram) is not int or vram < 0:
            raise OllamaGpuError(f"Ollama at {host} did not report valid GPU memory for {model!r}.")
        if vram == 0:
            raise OllamaGpuError(f"Ollama at {host} is running {model!r} on CPU (size_vram=0).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="load the named models before checking placement")
    parser.add_argument("--embed", metavar="MODEL", help="also load an embedding model when probing")
    parser.add_argument("host")
    parser.add_argument("models", nargs="+")
    args = parser.parse_args()
    if args.embed and not args.probe:
        parser.error("--embed requires --probe")
    try:
        if args.probe:
            for model in args.models:
                _request(args.host, "/api/generate", payload={"model": model, "stream": False}, timeout=120)
                check_gpu(args.host, [model], require_loaded=True)
            if args.embed:
                _request(args.host, "/api/embed", payload={"model": args.embed, "input": "GPU check"}, timeout=120)
                check_gpu(args.host, [*args.models, args.embed], require_loaded=True)
        else:
            check_gpu(args.host, args.models)
    except OllamaGpuError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
