import json
import time
from pathlib import Path
from uuid import uuid4

from config import project_path, load_yaml

TRACE_DIR = project_path(load_yaml("eval.yaml")["trace_dir"])


class Trace:
    def __init__(self, query):
        self._t0 = time.perf_counter()
        self.record = {
            "trace_id": uuid4().hex,
            "query": query,
            "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            "steps": [],
            "marks": {},
            "timing": None,
        }

    def _elapsed(self):
        """Seconds since this trace was created."""
        return time.perf_counter() - self._t0

    def step(self, title):
        number = len(self.record["steps"]) + 1
        print(f"\n[{number}] {title}")
        self.record["steps"].append({
            "step": number,
            "title": title,
            "start": round(self._elapsed(), 4),
            "data": {},
        })

    def add(self, **data):
        self.record["steps"][-1]["data"].update(data)

    def mark(self, name):
        """Record a named timestamp (seconds since the trace started)."""
        t = round(self._elapsed(), 4)
        self.record["marks"][name] = t
        return t

    def finish(self):
        """Compute per-step durations and store them in the record.

        Call this once, before save(), so the timing is included in the JSON.
        """
        total = round(self._elapsed(), 4)
        steps = self.record["steps"]

        step_timings = []
        for i, s in enumerate(steps):
            end = steps[i + 1]["start"] if i + 1 < len(steps) else total
            step_timings.append({
                "title": s["title"],
                "seconds": round(end - s["start"], 4),
            })

        self.record["timing"] = {
            "steps": step_timings,
            "marks": dict(self.record["marks"]),
            "total_seconds": total,
        }

    def print_timing_summary(self):
        """Print the timing stored by finish()."""
        timing = self.record["timing"]
        if timing is None:
            raise RuntimeError("call finish() before print_timing_summary()")

        mark_labels = {
            "database_search_done": "search done",
            "llm_called": "LLM called",
            "llm_start_writing": "start writing",
            "llm_done_writing": "done writing",
            "llm_answer_done": "answer done",
        }
        marks = [
            (mark_labels.get(name, name), timestamp)
            for name, timestamp in timing["marks"].items()
        ]

        print("\n--- TIMING ---")
        print("  timestamps")
        for label, timestamp in marks:
            print(f"    {label:<26} {timestamp:7.3f} s")
        print(f"    {'total':<26} {timing['total_seconds']:7.3f} s")
        print("  milestone durations")
        previous_label, previous_timestamp = ("start", 0.0)
        for label, timestamp in marks:
            print(
                f"    {previous_label} -> {label}: "
                f"{timestamp - previous_timestamp:7.3f} s"
            )
            previous_label, previous_timestamp = label, timestamp
        print(
            f"    {previous_label} -> total: "
            f"{timing['total_seconds'] - previous_timestamp:7.3f} s"
        )
        print("--------------")

    def save(self, suffix=""):
        # suffix keeps two traces saved in the same second apart (benchmark)
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        path = TRACE_DIR / f"trace_{time.strftime('%Y%m%d_%H%M%S')}{suffix}_{self.record['trace_id']}.json"
        path.write_text(
            json.dumps(self.record, indent=2, default=str, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"(trace: {path.name})")
        return path
