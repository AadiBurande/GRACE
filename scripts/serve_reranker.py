"""
Start, stop or check the GPU reranker server (RERANK_PROVIDER=llamacpp).

It runs bge-reranker-v2-m3 on the GPU with the llama-server that ships with
Ollama (app/vector/rerank_server.py). The API and the evaluation start it on
their own when it isn't running; this script is for doing it by hand.

Usage (from backend/):
    poetry run python ../scripts/serve_reranker.py start
    poetry run python ../scripts/serve_reranker.py status
    poetry run python ../scripts/serve_reranker.py stop     # frees its ~0.7 GB of VRAM
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.config.settings import settings  # noqa: E402
from app.vector import rerank_server  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["start", "stop", "status"])
    args = parser.parse_args()
    if args.action == "start":
        ok = rerank_server.ensure_running()
        print(f"reranker server {'up' if ok else 'NOT up'} at {settings.rerank_base_url} "
              f"(log: {rerank_server.LOG_PATH})")
        sys.exit(0 if ok else 1)
    if args.action == "stop":
        print(f"stopped {rerank_server.stop()} reranker server process(es)")
        return
    print(f"reranker server {'up' if rerank_server.is_up() else 'down'} at {settings.rerank_base_url}")


if __name__ == "__main__":
    main()
