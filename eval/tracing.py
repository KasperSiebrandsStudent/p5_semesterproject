import json
import time
from datetime import datetime, timezone
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from config import project_path, load_yaml

TRACE_DIR = project_path(load_yaml("eval.yaml")["trace_dir"])
_CURRENT_TRACE = ContextVar("execution_trace", default=None)


@contextmanager
def operation(kind, name, **details):
    """Record work in the active execution without coupling tools to the UI."""
    trace = _CURRENT_TRACE.get()
    if trace is None:
        yield {}
        return
    start = trace.elapsed()
    event = {"kind": kind, "name": name, "step": len(trace.record["steps"]),
             "start": round(start, 4), "status": "running", **details}
    trace.record["operations"].append(event)
    try:
        yield event
    except Exception as error:
        event.update(status="failed", error=type(error).__name__,
                     seconds=round(trace.elapsed() - start, 4))
        raise
    else:
        event.update(status="complete", seconds=round(trace.elapsed() - start, 4))


def ollama_timing(response):
    """Seconds from Ollama's own measurements of one call (the last chunk of a stream has them).

    ttft_seconds      time to first token: loading the model and reading the prompt, until the
                      first output token. The same for a streamed answer and a router's tool call,
                      and free of network time, so models and steps can be compared.
    generate_seconds  writing the output tokens after the first
    load_seconds      loading the model (0 when it was already in memory)
    """
    def seconds(field):
        value = response.get(field) if isinstance(response, dict) else getattr(response, field, None)
        return value / 1e9 if isinstance(value, (int, float)) else None

    load, prompt, generate = seconds("load_duration"), seconds("prompt_eval_duration"), seconds("eval_duration")
    if load is None and prompt is None:
        return {}
    return {"ttft_seconds": round((load or 0) + (prompt or 0), 4),
            "generate_seconds": None if generate is None else round(generate, 4),
            "load_seconds": None if load is None else round(load, 4)}


def record_usage(event, response):
    for key, field in (("input_tokens", "prompt_eval_count"), ("output_tokens", "eval_count"),
                       ("cached_input_tokens", "cached_input_tokens")):
        value = response.get(field) if isinstance(response, dict) else getattr(response, field, None)
        if isinstance(value, int):
            event[key] = value
    event.update(ollama_timing(response))


class Trace:
    def __init__(self, query):
        self._t0 = time.perf_counter()
        self.record = {
            "query": query,
            "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            # wall clock with milliseconds, so the steps (seconds from here) can be placed in time
            "started_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "steps": [],
            "marks": {},
            "operations": [],
            "timing": None,
        }

    @contextmanager
    def capture(self):
        token = _CURRENT_TRACE.set(self)
        try:
            yield
        finally:
            _CURRENT_TRACE.reset(token)

    def elapsed(self):
        """Seconds since this trace was created."""
        return time.perf_counter() - self._t0

    def step(self, title):
        number = len(self.record["steps"]) + 1
        print(f"\n[{number}] {title}")
        self.record["steps"].append({
            "step": number,
            "title": title,
            "start": round(self.elapsed(), 4),
            "data": {},
        })

    def add(self, **data):
        self.record["steps"][-1]["data"].update(data)

    def mark(self, name):
        """Record a named timestamp (seconds since the trace started)."""
        t = round(self.elapsed(), 4)
        self.record["marks"][name] = t
        return t

    def finish(self):
        """Compute per-step durations and store them in the record.

        Call this once, before save(), so the timing is included in the JSON.
        """
        total = round(self.elapsed(), 4)
        steps = self.record["steps"]

        step_timings = []
        for i, s in enumerate(steps):
            end = steps[i + 1]["start"] if i + 1 < len(steps) else total
            step_timings.append({
                "title": s["title"],
                "start": s["start"],  # seconds from the question
                "end": round(end, 4),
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
        TRACE_DIR.mkdir(exist_ok=True)
        path = TRACE_DIR / f"trace_{time.strftime('%Y%m%d_%H%M%S')}{suffix}.json"
        path.write_text(
            json.dumps(self.record, indent=2, default=str, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"(trace: {path.name})")
