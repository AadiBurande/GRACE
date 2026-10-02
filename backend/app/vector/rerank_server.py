"""
The GPU reranker server for RERANK_PROVIDER=llamacpp.

bge-reranker-v2-m3 (Q8_0 GGUF, RERANK_GGUF) behind llama.cpp's /v1/rerank,
run by the llama-server.exe and CUDA backend that ship with Ollama, so
nothing extra is installed; the model file is fetched once into the Hugging
Face cache. Measured in Phase 2: 0.39 s per 20 candidates on the RTX 4050,
0.72 GB of VRAM, the same top 8 as the CPU cross-encoder in fp32.

`ensure_running()` starts the server when it isn't up (the API and the
evaluation call it); `scripts/serve_reranker.py` starts, stops or checks it.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)

LOG_PATH = Path(settings.data_dir) / "logs" / "rerank_server.log"


def _address() -> tuple[str, int]:
    url = urlparse(settings.rerank_base_url or "http://127.0.0.1:8091/v1")
    return url.hostname or "127.0.0.1", url.port or 8091


def server_exe() -> Path:
    if settings.rerank_server_exe:
        return Path(settings.rerank_server_exe)
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "lib" / "ollama" / "llama-server.exe"


def model_file() -> str:
    """Local path of the GGUF (downloaded into the Hugging Face cache on first use)."""
    from huggingface_hub import hf_hub_download

    repo, _, name = settings.rerank_gguf.partition(":")
    try:
        return hf_hub_download(repo, name, local_files_only=True)   # no network once cached
    except Exception:
        return hf_hub_download(repo, name)


def command(model_path: str) -> List[str]:
    host, port = _address()
    # A reranker reads each (query, passage) pair as one sequence: the batch must hold the longest pair
    return [str(server_exe()), "-m", model_path, "--rerank", "-ngl", "99", "-c", "8192", "-b", "8192",
            "-ub", "8192", "-np", "1", "--host", host, "--port", str(port), "--no-webui"]


def environment() -> Dict[str, str]:
    """llama-server finds Ollama's CUDA backend only when pointed at it."""
    lib = server_exe().parent
    cuda = next((lib / d for d in ("cuda_v13", "cuda_v12") if (lib / d / "ggml-cuda.dll").exists()), None)
    env = dict(os.environ)
    if cuda:
        env["PATH"] = f"{cuda}{os.pathsep}{lib}{os.pathsep}{env.get('PATH', '')}"
        env["GGML_BACKEND_PATH"] = str(cuda / "ggml-cuda.dll")
    return env


def is_up(timeout: float = 2.0) -> bool:
    host, port = _address()
    try:
        return httpx.get(f"http://{host}:{port}/health", timeout=timeout).status_code == 200
    except httpx.HTTPError:
        return False


def start() -> Optional[subprocess.Popen]:
    """Start the server detached from this process (it keeps running, like Ollama)."""
    exe = server_exe()
    if not exe.exists():
        logger.warning("rerank_server_missing", exe=str(exe))
        return None
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    log = LOG_PATH.open("a", encoding="utf-8")
    proc = subprocess.Popen(command(model_file()), stdout=log, stderr=subprocess.STDOUT, env=environment(),
                            creationflags=flags)
    logger.info("rerank_server_started", pid=proc.pid, log=str(LOG_PATH))
    return proc


def ensure_running(timeout_s: float = 90.0) -> bool:
    if is_up():
        return True
    if start() is None:
        return False
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if is_up():
            return True
        time.sleep(1)
    logger.warning("rerank_server_not_ready", seconds=timeout_s, log=str(LOG_PATH))
    return False


def stop() -> int:
    """Stop servers started for reranking (matched by the --rerank flag and port). Returns how many."""
    import psutil

    _, port = _address()
    stopped = 0
    for p in psutil.process_iter(["name", "cmdline"]):
        cmd = p.info.get("cmdline") or []
        if "--rerank" in cmd and str(port) in cmd:
            p.terminate()
            stopped += 1
    return stopped
