import json
from types import SimpleNamespace

import pytest

from data import clock
from data.psm import live
from eval.benchmark import __main__ as runner, freeze, runs, suite
from eval.benchmark.gemini_replay import GeminiReplay
from models.gemini_decision import GeminiDecisionModel


def test_gemini_router_uses_decision_and_extracts_only_for_search(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-token")
    router = GeminiDecisionModel()
    monkeypatch.setattr(router, "_classify", lambda _: {"choice": "llm_answer"})

    def unexpected_extraction(_):
        pytest.fail("A direct reply does not need search arguments.")

    monkeypatch.setattr(router, "_extract", unexpected_extraction)
    assert router.route("Hello!") == {"tool": "llm_answer"}

    monkeypatch.setattr(router, "_classify", lambda _: {"choice": "search_db"})
    monkeypatch.setattr(router, "_extract", lambda _: json.dumps({
        "query": "Rowing", "max_duration_minutes": 50, "unknown": "ignored",
    }))
    route = router.route("Find documentaries about rowing under 50 minutes.")
    assert route["query"] == "rowing"
    assert route["filters"] == {"max_duration_minutes": "50"}


def test_replay_preserves_baseline_and_runs_only_gemini(tmp_path, monkeypatch):
    baseline = tmp_path / "v020_20261201-0838"
    raw = baseline / "raw"
    planned = suite.plan()
    timestamp = "2026-12-01T08:38:33+00:00"
    snapshots = {source: [{"title": source}] for source in freeze.live_sources()}
    fingerprint = {"ids_sha256": "baseline"}
    freeze_info = {"before": fingerprint, "after": fingerprint, "frozen_at": timestamp,
                   "guides": {source: len(rows) for source, rows in snapshots.items()}}
    case = {"id": "test", "question": "What's on tonight?", "expected_answer": ""}
    baseline_rows = [dict(case, variant=v["name"], repeat=1) for v in planned["variants"]]
    original = {
        "meta": {"plan": planned, "suite": suite.SUITE, "cases": {"questions": 1},
                 "freeze": freeze_info, "repeats": 1},
        "runs": baseline_rows,
        "experiments": {tag: {"original": True} for tag in planned["experiments"]},
    }
    runs.write_json(baseline / "manifest.json", {"status": "done"})
    runs.write_json(raw / "results.json", original)
    runs.write_json(raw / "guides.json", {"fetched_at": timestamp, "guides": snapshots})
    runs.write_json(raw / "cases.json", [case])
    monkeypatch.setattr(freeze, "LOCK", tmp_path / "catalogue.lock")
    monkeypatch.setattr(freeze, "fingerprint", lambda _: fingerprint)
    monkeypatch.setattr(runner, "load_pipeline", lambda: SimpleNamespace(indexes={}))
    replay = GeminiReplay(baseline)
    with pytest.raises(ValueError, match="only runs dm2"):
        GeminiReplay(baseline, selected=["dm1", "dm2"])
    called = []

    def run_variant(cases, variants, _search, _routers, _repeats, _similarity, **kwargs):
        assert cases == [case]
        assert clock.now().isoformat() == timestamp
        for source, rows in snapshots.items():
            assert live.GUIDE.records(source) == rows
        name = variants[0]["name"]
        assert variants[0]["answer"]
        assert variants[0]["answer_model"] == "gpt-oss:20b"
        called.append(name)
        row = dict(case, variant=name, repeat=1)
        kwargs["done"](row)
        return [row]

    monkeypatch.setattr(runner, "run_all", run_variant)
    result = runs.read_json(suite.run_suite("v021_20261209-1000", folder=tmp_path, replay=replay))
    assert called == ["gemini"]
    assert replay.plan["experiments"] == {"dm2": ["gemini"]}
    assert result["meta"]["plan"]["experiments"]["dm2"] == [*planned["experiments"]["dm2"], "gemini"]
    for tag in planned["experiments"].keys() - {"dm2"}:
        assert result["meta"]["plan"]["experiments"][tag] == planned["experiments"][tag]
        assert result["experiments"][tag] == original["experiments"][tag]
    assert result["runs"][:len(baseline_rows)] == baseline_rows
    assert runs.read_json(raw / "results.json") == original
    assert clock.FROZEN is None

    monkeypatch.setattr(freeze, "fingerprint", lambda _: {"ids_sha256": "changed"})
    called.clear()
    with pytest.raises(ValueError, match="catalogue differs"):
        suite.run_suite("v022_20261209-1000", folder=tmp_path, replay=replay)
    assert called == []
    assert not freeze.LOCK.exists()
