"""
Peak GPU and RAM use during an evaluation run.

A background thread samples once a second: GPU memory in use (nvidia-smi,
whole GPU — the desktop's share is measured before the run starts), system
RAM in use, and the resident memory of the Ollama processes and of this
Python process (models, reranker, Chroma). Every few seconds it also asks
Ollama which models are loaded and how much of each sits in VRAM: a model
that does not fit runs partly on the CPU, which explains slow tokens/sec.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

import psutil

from app.config.settings import settings


def _gpu_used_mb() -> Optional[float]:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip().splitlines()
        return float(out[0].split(",")[0]) if out else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _ollama_rss_gb() -> float:
    total = 0
    for p in psutil.process_iter(["name", "memory_info"]):
        name = (p.info.get("name") or "").lower()
        if name.startswith("ollama") or "llama" in name:
            mem = p.info.get("memory_info")
            total += mem.rss if mem else 0
    return total / 1e9


def _ollama_loaded() -> List[Dict[str, Any]]:
    """Ollama's /api/ps: each loaded model's total size and the part held in VRAM."""
    try:
        with urllib.request.urlopen(settings.ollama_base_url.rstrip("/") + "/api/ps", timeout=2) as r:
            return json.loads(r.read()).get("models") or []
    except (OSError, ValueError):
        return []


class ResourceMonitor:
    """Context manager: `with ResourceMonitor() as mon: …; mon.report()`."""

    def __init__(self, interval_s: float = 1.0, ps_every: int = 5) -> None:
        self.interval_s = interval_s
        self.ps_every = ps_every
        # model name → largest footprint seen and the lowest share of it on the GPU
        self.models: Dict[str, Dict[str, Any]] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.baseline: Dict[str, Optional[float]] = {}
        self.peak: Dict[str, float] = {}
        self.samples = 0

    def _sample(self) -> Dict[str, Optional[float]]:
        vm = psutil.virtual_memory()
        return {
            "gpu_used_mb": _gpu_used_mb(),
            "ram_used_gb": round((vm.total - vm.available) / 1e9, 2),
            "ram_available_gb": round(vm.available / 1e9, 2),
            "ollama_rss_gb": round(_ollama_rss_gb(), 2),
            "python_rss_gb": round(psutil.Process().memory_info().rss / 1e9, 2),
        }

    def _record_models(self) -> None:
        for m in _ollama_loaded():
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            if not size:
                continue
            seen = self.models.setdefault(m.get("name", "?"), {"size_gb": 0.0, "gpu_share": 1.0})
            seen["size_gb"] = max(seen["size_gb"], round(size / 1e9, 2))
            seen["gpu_share"] = min(seen["gpu_share"], round(vram / size, 2))
            seen["context_length"] = m.get("context_length")

    def _loop(self) -> None:
        while not self._stop.is_set():
            s = self._sample()
            if self.samples % self.ps_every == 0:
                self._record_models()
            self.samples += 1
            for k, v in s.items():
                if v is None:
                    continue
                if k == "ram_available_gb":
                    self.peak[k] = min(self.peak.get(k, v), v)   # the low point matters here
                else:
                    self.peak[k] = max(self.peak.get(k, v), v)
            self._stop.wait(self.interval_s)

    def __enter__(self) -> "ResourceMonitor":
        self.baseline = self._sample()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def report(self) -> Dict[str, object]:
        gpu0 = self.baseline.get("gpu_used_mb")
        return {
            "before_run": self.baseline,
            "peak": {**self.peak, "min_ram_available_gb": self.peak.get("ram_available_gb")},
            "peak_gpu_above_baseline_mb": (round(self.peak["gpu_used_mb"] - gpu0)
                                           if gpu0 is not None and "gpu_used_mb" in self.peak else None),
            "samples": self.samples,
            # gpu_share < 1: that fraction of the model ran from VRAM, the rest on the CPU
            "ollama_models": self.models,
        }
