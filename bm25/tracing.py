import json
import time
from pathlib import Path

TRACE_DIR = Path(__file__).parent / "traces"


class Trace:
    def __init__(self, query):
        self.record = {
            "query": query,
            "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            "steps": [],
        }

    def step(self, title):
        number = len(self.record["steps"]) + 1
        print(f"\n{'=' * 70}\nSTEP {number}: {title}\n{'=' * 70}")
        self.record["steps"].append({"step": number, "title": title, "data": {}})

    def add(self, **data):
        self.record["steps"][-1]["data"].update(data)

    def save(self):
        TRACE_DIR.mkdir(exist_ok=True)
        path = TRACE_DIR / f"trace_{time.strftime('%Y%m%d_%H%M%S')}.json"
        path.write_text(json.dumps(self.record, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
        print(f"\nTrace saved to {path}")