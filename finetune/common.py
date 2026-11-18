"""What training, evaluation and the chat share: the prompt, the tools and the call format."""

import json
import re
from pathlib import Path

from config import ROOT
from models.tool import FINETUNED_PROMPT, TOOLS


def load_config():
    """finetune/config.yaml."""
    import yaml

    with (ROOT / "finetune" / "config.yaml").open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def path(value):
    path_ = Path(value)
    return path_ if path_.is_absolute() else ROOT / path_


def messages(question, call=None):
    """The chat messages of one example: the prompt, the question and, for training, the call."""
    result = [
        {"role": "developer", "content": FINETUNED_PROMPT},
        {"role": "user", "content": question},
    ]
    if call is not None:
        result.append({
            "role": "assistant",
            "tool_calls": [{"type": "function", "function": {
                "name": call["name"], "arguments": call.get("arguments") or {},
            }}],
        })
    return result


def read_jsonl(file):
    with open(file, encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(file, rows):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


# FunctionGemma writes a call as call:name{key:<escape>value<escape>,key:3}
CALL_RE = re.compile(r"call:(\w+)\s*\{(.*?)\}(?:<end_function_call>|$|\s|<)", re.DOTALL)
ARG_RE = re.compile(r'(\w+)\s*:\s*(?:<escape>(.*?)<escape>|"([^"]*)"|([^,}]+))', re.DOTALL)


def parse_call(text):
    """The first call in the raw text of the model, as {"name", "arguments"}, or None."""
    match = CALL_RE.search(text or "")
    if not match:
        return None
    arguments = {}
    for arg in ARG_RE.finditer(match.group(2)):
        value = next((g for g in arg.groups()[1:] if g is not None), "").strip()
        if value:
            arguments[arg.group(1)] = value
    return {"name": match.group(1), "arguments": arguments}


def normalise(value):
    """Compare values the way the chat uses them: case, spaces and 2010 == "2010"."""
    text = re.sub(r"\s+", " ", str(value)).strip().casefold()
    try:
        number = float(text)
        return f"{number:g}"
    except ValueError:
        return text


__all__ = ["TOOLS", "FINETUNED_PROMPT", "load_config", "messages", "normalise", "parse_call",
           "path", "read_jsonl", "write_jsonl"]
