"""
ResourceMonitor: peaks, and how much of each Ollama model sat in VRAM.

A model that does not fit the GPU runs partly on the CPU; the evaluation
reports that share so a slow model's tokens/sec can be explained.
"""

from app.evaluation import resources


def test_model_gpu_share_keeps_the_worst_split(monkeypatch):
    snapshots = iter([
        [{"name": "qwen3.5:9b", "size": 8_000_000_000, "size_vram": 6_000_000_000, "context_length": 8192}],
        [{"name": "qwen3.5:9b", "size": 8_000_000_000, "size_vram": 4_000_000_000, "context_length": 8192},
         {"name": "nomic-embed-text:latest", "size": 323_000_000, "size_vram": 323_000_000}],
    ])
    monkeypatch.setattr(resources, "_ollama_loaded", lambda: next(snapshots))
    mon = resources.ResourceMonitor()
    mon._record_models()
    mon._record_models()
    models = mon.report()["ollama_models"]
    assert models["qwen3.5:9b"] == {"size_gb": 8.0, "gpu_share": 0.5, "context_length": 8192}
    assert models["nomic-embed-text:latest"]["gpu_share"] == 1.0


def test_ollama_down_records_nothing(monkeypatch):
    def refuse(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(resources.urllib.request, "urlopen", refuse)
    assert resources._ollama_loaded() == []
    mon = resources.ResourceMonitor()
    mon._record_models()
    assert mon.report()["ollama_models"] == {}
