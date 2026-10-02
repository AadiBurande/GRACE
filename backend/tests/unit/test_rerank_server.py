"""
The GPU reranker server (RERANK_PROVIDER=llamacpp): command line, CUDA
backend discovery and the start-if-down logic. No real server is started.
"""

from app.vector import rerank_server as rs


def _fake_ollama(tmp_path, with_cuda=True):
    lib = tmp_path / "ollama" / "lib" / "ollama"
    lib.mkdir(parents=True)
    (lib / "llama-server.exe").write_text("")
    if with_cuda:
        (lib / "cuda_v13").mkdir()
        (lib / "cuda_v13" / "ggml-cuda.dll").write_text("")
    return lib


def test_command_serves_rerank_on_the_configured_port(monkeypatch, tmp_path):
    lib = _fake_ollama(tmp_path)
    monkeypatch.setattr(rs.settings, "rerank_server_exe", str(lib / "llama-server.exe"))
    monkeypatch.setattr(rs.settings, "rerank_base_url", "http://127.0.0.1:8099/v1")
    cmd = rs.command("model.gguf")
    assert cmd[0].endswith("llama-server.exe") and "--rerank" in cmd
    assert cmd[cmd.index("--port") + 1] == "8099" and cmd[cmd.index("-ngl") + 1] == "99"
    assert cmd[cmd.index("-m") + 1] == "model.gguf"


def test_environment_points_llama_server_at_ollamas_cuda_backend(monkeypatch, tmp_path):
    lib = _fake_ollama(tmp_path)
    monkeypatch.setattr(rs.settings, "rerank_server_exe", str(lib / "llama-server.exe"))
    env = rs.environment()
    assert env["GGML_BACKEND_PATH"].endswith("ggml-cuda.dll")
    assert env["PATH"].startswith(str(lib / "cuda_v13"))


def test_environment_without_cuda_leaves_path_alone(monkeypatch, tmp_path):
    lib = _fake_ollama(tmp_path, with_cuda=False)
    monkeypatch.setattr(rs.settings, "rerank_server_exe", str(lib / "llama-server.exe"))
    assert "GGML_BACKEND_PATH" not in rs.environment()


def test_ensure_running_starts_only_when_down(monkeypatch):
    started = []
    states = iter([False, False, True])
    monkeypatch.setattr(rs, "is_up", lambda timeout=2.0: next(states))
    monkeypatch.setattr(rs, "start", lambda: started.append(1) or object())
    monkeypatch.setattr(rs.time, "sleep", lambda s: None)
    assert rs.ensure_running(timeout_s=5) is True and started == [1]

    monkeypatch.setattr(rs, "is_up", lambda timeout=2.0: True)
    started.clear()
    assert rs.ensure_running() is True and started == []


def test_ensure_running_fails_when_the_binary_is_missing(monkeypatch):
    monkeypatch.setattr(rs, "is_up", lambda timeout=2.0: False)
    monkeypatch.setattr(rs, "start", lambda: None)
    assert rs.ensure_running(timeout_s=1) is False
