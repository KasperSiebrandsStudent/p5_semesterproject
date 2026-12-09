import json
import sys

import pytest

from models import ollama_gpu


HOST = "http://ollama.test:11434"


def test_cpu_only_fails_for_the_named_model(monkeypatch):
    models = [
        {"model": "unrelated:latest", "size_vram": 0},
        {"name": "bge-m3:latest", "size_vram": 1024},
        {"model": "gpt-oss:20b", "size_vram": 0},
    ]
    monkeypatch.setattr(ollama_gpu, "_request", lambda *_: {"models": models})
    ollama_gpu.check_gpu(HOST, ["bge-m3", "evicted"])
    with pytest.raises(ollama_gpu.OllamaGpuError, match="gpt-oss:20b.*CPU"):
        ollama_gpu.check_gpu(HOST, ["gpt-oss:20b"])
    with pytest.raises(ollama_gpu.OllamaGpuError, match="did not load"):
        ollama_gpu.check_gpu(HOST, ["evicted"], require_loaded=True)


def test_jenkins_probe_loads_the_model_and_exits_nonzero_on_cpu(monkeypatch, capsys):
    calls = []

    def request(host, path, *, payload=None, timeout=5):
        assert host == HOST
        calls.append((path, payload))
        return {"models": [{"model": "gpt-oss:20b", "size_vram": 0}]} if path == "/api/ps" else {}

    monkeypatch.setattr(ollama_gpu, "_request", request)
    monkeypatch.setattr(sys, "argv", ["ollama_gpu", "--probe", HOST, "gpt-oss:20b"])
    with pytest.raises(SystemExit) as result:
        ollama_gpu.main()
    assert result.value.code == 1
    assert "gpt-oss:20b" in capsys.readouterr().err
    assert calls == [("/api/generate", {"model": "gpt-oss:20b", "stream": False}), ("/api/ps", None)]


@pytest.mark.parametrize("embedding_vram", [2048, 0])
def test_gemini_preflight_checks_embedding_gpu_placement(monkeypatch, embedding_vram):
    models = [{"model": "gpt-oss:20b", "size_vram": 4096}]

    def request(host, path, *, payload=None, timeout=5):
        assert host == HOST
        if path == "/api/embed":
            assert payload == {"model": "bge-m3", "input": "GPU check"}
            models.append({"model": "bge-m3:latest", "size_vram": embedding_vram})
        return {"models": models} if path == "/api/ps" else {}

    monkeypatch.setattr(ollama_gpu, "_request", request)
    monkeypatch.setattr(sys, "argv", ["ollama_gpu", "--probe", "--embed", "bge-m3", HOST, "gpt-oss:20b"])
    if embedding_vram:
        ollama_gpu.main()
    else:
        with pytest.raises(SystemExit) as result:
            ollama_gpu.main()
        assert result.value.code == 1


def test_suite_stops_on_cpu_fallback_and_preserves_earlier_answers(tmp_path, monkeypatch):
    from eval.benchmark import __main__ as cli
    from eval.benchmark import freeze, suite
    from tests.test_benchmark_answer_skip import pipeline

    cases = tmp_path / "cases.csv"
    cases.write_text("id,question,language,category,expected_tool\n"
                     "first,Find a film,en,topic,search_db\n"
                     "second,Find another film,en,topic,search_db\n"
                     "third,Find a third film,en,topic,search_db\n")
    search, routers, calls = pipeline(monkeypatch)
    routers.get("functiongemma").model = "functiongemma-p5"
    monkeypatch.setattr(cli, "load_pipeline", lambda: search)
    monkeypatch.setattr(suite.setups, "Routers", lambda: routers)
    monkeypatch.setitem(suite.SETTINGS["benchmark"], "cases", str(cases))
    monkeypatch.setitem(suite.SUITE, "workers", 1)
    monkeypatch.setattr(freeze, "LOCK", tmp_path / "frozen.lock")
    monkeypatch.setattr(freeze, "live_sources", lambda: [])

    def placement(*_):
        return {"models": [{"name": "gpt-oss:20b", "size_vram": 4096 if calls["write"] < 2 else 0}]}

    monkeypatch.setattr(ollama_gpu, "_request", placement)
    with pytest.raises(ollama_gpu.OllamaGpuError, match="gpt-oss:20b.*CPU"):
        suite.run_suite("v001_gpu", selected=["pl1"], folder=tmp_path)

    folder = tmp_path / "v001_gpu"
    progress = json.loads((folder / "progress.json").read_text())
    assert progress["status"] == "failed"
    assert progress["done_runs"] == 1 and progress["started_runs"] == 2
    assert "size_vram=0" in progress["error"]
    answers = (folder / "raw/answers.jsonl").read_text().splitlines()
    assert [json.loads(answer)["id"] for answer in answers] == ["first"]
    assert not (folder / "raw/results.json").exists()
    assert calls["write"] == 2
