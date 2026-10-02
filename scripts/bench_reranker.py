"""
Where can the reranker run? bge-reranker-v2-m3 on the CPU (fp32, bf16) and on
the GPU (Q8_0 GGUF through the llama-server that ships with Ollama, called via
GRACE's own llamacpp rerank provider).

For the same 20 real candidates per question (top 20 of the current index) it
reports seconds per rerank and whether each variant keeps the CPU fp32 top 8
(the scores the retrieval benchmark used).

Usage (from backend/, with nothing else using the GPU):
    poetry run python ../scripts/bench_reranker.py --out eval/results/<run>_retrieval/reranker_speed.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.llm.ollama_provider import OllamaProvider  # noqa: E402
from app.llm.openai_compat_provider import OpenAICompatProvider  # noqa: E402
from app.vector.chroma_client import chroma_client  # noqa: E402
from app.vector.reranker import _to_unit  # noqa: E402

MODEL = "BAAI/bge-reranker-v2-m3"
GGUF = ("gpustack/bge-reranker-v2-m3-GGUF", "bge-reranker-v2-m3-Q8_0.gguf")
SERVER = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "lib" / "ollama" / "llama-server.exe"
PORT = 8091
QUESTIONS = [
    "Which accounting firm audits Intel's financial statements?",
    "How does Applied Materials describe its role in the semiconductor industry?",
    "What revenue did Micron report for fiscal 2025?",
    "Which indices does NVIDIA's stock performance graph compare against?",
    "Who is Texas Instruments' CEO, and why does TI invest in 300-mm manufacturing?",
    "What does AMD compare its stock against in its cumulative total return graph?",
]


def gpu_mb() -> float:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return float(out.strip().splitlines()[0])


def top8(scores: list[float]) -> set[int]:
    return set(sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:8])


async def candidate_sets() -> list[tuple[str, list[str]]]:
    embedder = OllamaProvider(embed_model=settings.embed_model)
    coll = chroma_client.get_or_create_collection()
    sets = []
    for q in QUESTIONS:
        emb = (await embedder.embed([settings.embed_query_prefix + q]))[0]
        sets.append((q, coll.query(query_embeddings=[emb], n_results=20, include=["documents"])["documents"][0]))
    async with httpx.AsyncClient() as c:          # leave the GPU to the reranker
        await c.post(f"{settings.ollama_base_url}/api/generate", json={"model": settings.embed_model, "keep_alive": 0})
    return sets


def cpu_runs(sets: list[tuple[str, list[str]]]) -> tuple[dict, list[list[float]]]:
    import torch
    from sentence_transformers import CrossEncoder

    out, reference = {}, []
    for name, dtype in (("cpu_fp32", torch.float32), ("cpu_bf16", torch.bfloat16)):
        model = CrossEncoder(MODEL, device="cpu", max_length=512, model_kwargs={"dtype": dtype})
        model.predict([("warm", "up")])
        times, agree = [], []
        for i, (q, docs) in enumerate(sets):
            started = time.time()
            scores = _to_unit([float(x) for x in model.predict([(q, d) for d in docs], batch_size=8,
                                                               show_progress_bar=False)])
            times.append(time.time() - started)
            if name == "cpu_fp32":
                reference.append(scores)
            agree.append(top8(scores) == top8(reference[i]))
        out[name] = {"seconds_per_query": round(sum(times) / len(times), 2),
                     "same_top8_as_cpu_fp32": f"{sum(agree)}/{len(agree)}"}
        print(name, out[name], flush=True)
        del model
    return out, reference


async def gpu_run(sets: list[tuple[str, list[str]]], reference: list[list[float]], log_path: Path) -> dict:
    from huggingface_hub import hf_hub_download

    gguf = hf_hub_download(*GGUF)
    cuda = SERVER.parent / "cuda_v13"            # Ollama's CUDA backend for llama.cpp
    env = {**os.environ, "PATH": f"{cuda}{os.pathsep}{SERVER.parent}{os.pathsep}{os.environ['PATH']}",
           "GGML_BACKEND_PATH": str(cuda / "ggml-cuda.dll")}
    before = gpu_mb()
    with log_path.open("w", encoding="utf-8") as log:
        server = subprocess.Popen([str(SERVER), "-m", gguf, "--rerank", "-ngl", "99", "-c", "8192", "-b", "8192",
                                   "-ub", "8192", "-np", "1", "--host", "127.0.0.1", "--port", str(PORT),
                                   "--no-webui"], stdout=log, stderr=subprocess.STDOUT, env=env)
        try:
            for _ in range(120):
                try:
                    if httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            client = OpenAICompatProvider(base_url=f"http://127.0.0.1:{PORT}/v1", model="bge-reranker-v2-m3")
            await client.rerank("warm up", ["a", "b"])
            times, agree = [], []
            for (q, docs), ref in zip(sets, reference):
                started = time.time()
                scores = _to_unit(await client.rerank(q, docs))
                times.append(time.time() - started)
                agree.append(top8(scores) == top8(ref))
            result = {"seconds_per_query": round(sum(times) / len(times), 2),
                      "same_top8_as_cpu_fp32": f"{sum(agree)}/{len(agree)}",
                      "vram_mb": round(gpu_mb() - before), "model_file": f"{GGUF[0]}/{GGUF[1]}"}
        finally:
            server.terminate()
            server.wait(timeout=30)
    print("gpu_q8_llama_server", result, flush=True)
    return result


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    chroma_client.connect()
    sets = await candidate_sets()
    results, reference = cpu_runs(sets)
    results["gpu_q8_llama_server"] = await gpu_run(sets, reference, args.out.with_name("llama_server_rerank.log"))
    results["setup"] = {"questions": len(sets), "candidates": 20, "index": settings.chroma_collection_name,
                        "cpu": "8 torch threads", "max_length_cpu": 512}
    args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
