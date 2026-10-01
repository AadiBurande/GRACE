"""
Environment checker — reports hardware, Ollama, GPU, and Neo4j status.

Usage:
    poetry run python ../scripts/check_env.py

Saves report to backend/debug_runs/ENV.md
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import httpx


async def check_ollama() -> dict:
    """Check Ollama status, loaded models, and VRAM usage."""
    info = {
        "status": "unknown",
        "version": "unknown",
        "models_loaded": [],
        "model_spilling": False,
    }
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            # Version
            try:
                r = await client.get("http://localhost:11434/api/version")
                r.raise_for_status()
                info["version"] = r.json().get("version", "unknown")
            except Exception:
                pass

            # Currently loaded models
            r = await client.get("http://localhost:11434/api/ps")
            r.raise_for_status()
            data = r.json()
            for m in data.get("models", []):
                model_info = {
                    "name": m.get("name", "?"),
                    "size": m.get("size", 0),
                    "size_vram": m.get("size_vram", 0),
                    "digest": m.get("digest", "")[:12],
                }
                total = model_info["size"]
                vram = model_info["size_vram"]
                if total > 0 and vram < total:
                    model_info["spilling"] = True
                    model_info["pct_gpu"] = round(vram / total * 100, 1)
                    info["model_spilling"] = True
                else:
                    model_info["spilling"] = False
                    model_info["pct_gpu"] = 100.0 if total > 0 else 0
                info["models_loaded"].append(model_info)

            # Available models
            r = await client.get("http://localhost:11434/api/tags")
            r.raise_for_status()
            info["available_models"] = [
                m.get("name", "") for m in r.json().get("models", [])
            ]
            info["status"] = "healthy"

    except httpx.ConnectError:
        info["status"] = "unreachable"
        info["error"] = "Cannot connect to Ollama at localhost:11434"
    except Exception as e:
        info["status"] = "error"
        info["error"] = str(e)

    return info


def check_gpu() -> dict:
    """Check GPU memory via nvidia-smi."""
    info = {"available": False}
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0:
            parts = result.stdout.strip().split(", ")
            if len(parts) >= 4:
                info["available"] = True
                info["name"] = parts[0]
                info["memory_total_mib"] = int(parts[1])
                info["memory_used_mib"] = int(parts[2])
                info["memory_free_mib"] = int(parts[3])
    except FileNotFoundError:
        info["error"] = "nvidia-smi not found"
    except Exception as e:
        info["error"] = str(e)
    return info


def check_system_ram() -> dict:
    """Check system RAM usage."""
    info = {}
    try:
        import psutil
        mem = psutil.virtual_memory()
        info["total_gb"] = round(mem.total / (1024**3), 1)
        info["used_gb"] = round(mem.used / (1024**3), 1)
        info["available_gb"] = round(mem.available / (1024**3), 1)
        info["percent_used"] = mem.percent
    except ImportError:
        # Fallback for Windows without psutil
        try:
            result = subprocess.run(
                ["powershell", "-Command",
                 "[math]::Round((Get-CimInstance Win32_OperatingSystem).TotalVisibleMemorySize/1MB,1),"
                 "[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB,1)"],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0:
                lines = result.stdout.strip().split("\n")
                if len(lines) >= 2:
                    info["total_gb"] = float(lines[0].strip())
                    info["available_gb"] = float(lines[1].strip())
        except Exception as e:
            info["error"] = str(e)
    return info


def check_pipeline_config() -> dict:
    """Check pipeline configuration values."""
    try:
        from app.config.settings import settings
        return {
            "ollama_model": settings.ollama_model,
            "ollama_embedding_model": settings.ollama_embedding_model,
            "ollama_base_url": settings.ollama_base_url,
            "confidence_threshold": settings.confidence_threshold,
            "max_escalations_per_sq": settings.max_escalations_per_sq,
            "chroma_collection": settings.chroma_collection_name,
            "chroma_persist_dir": settings.chroma_persist_dir,
            "neo4j_uri": settings.neo4j_uri,
            # num_ctx is hard-coded in ollama_provider.py, report it
            "num_ctx_default": 3072,
            "num_ctx_note": "Hard-coded in ollama_provider.py line 102",
        }
    except Exception as e:
        return {"error": str(e)}


def check_ollama_env_vars() -> dict:
    """Check recommended Ollama environment variables."""
    recommended = {
        "OLLAMA_FLASH_ATTENTION": "1",
        "OLLAMA_KV_CACHE_TYPE": "q8_0",
        "OLLAMA_MAX_LOADED_MODELS": "1",
        "OLLAMA_KEEP_ALIVE": "30m",
    }
    result = {}
    for var, rec_val in recommended.items():
        actual = os.environ.get(var)
        result[var] = {
            "recommended": rec_val,
            "actual": actual or "(not set)",
            "ok": actual == rec_val if actual else False,
        }
    return result


async def check_neo4j_memory() -> dict:
    """Check Neo4j memory settings if accessible."""
    info = {"readable": False}
    try:
        from app.graph.neo4j_client import neo4j_client
        await neo4j_client.connect()
        # Try to read memory settings via Cypher
        records = await neo4j_client.execute_read(
            "CALL dbms.listConfig() YIELD name, value "
            "WHERE name IN ['server.memory.heap.max_size', 'server.memory.pagecache.size', "
            "'dbms.memory.heap.max_size', 'dbms.memory.pagecache.size'] "
            "RETURN name, value"
        )
        if records:
            info["readable"] = True
            for rec in records:
                info[rec.get("name", "?")] = rec.get("value", "?")
        else:
            info["note"] = "dbms.listConfig() returned no matching entries (may need admin access)"
        await neo4j_client.close()
    except Exception as e:
        info["error"] = str(e)
    return info


def format_report(results: dict) -> str:
    """Format results as a Markdown report."""
    lines = ["# GRACE Environment Report\n"]

    # GPU
    gpu = results.get("gpu", {})
    lines.append("## GPU")
    if gpu.get("available"):
        lines.append(f"- **Name:** {gpu['name']}")
        lines.append(f"- **VRAM Total:** {gpu['memory_total_mib']} MiB")
        lines.append(f"- **VRAM Used:** {gpu['memory_used_mib']} MiB")
        lines.append(f"- **VRAM Free:** {gpu['memory_free_mib']} MiB")
    else:
        lines.append(f"- GPU not available: {gpu.get('error', 'unknown')}")
    lines.append("")

    # System RAM
    ram = results.get("system_ram", {})
    lines.append("## System RAM")
    if "total_gb" in ram:
        lines.append(f"- **Total:** {ram['total_gb']} GB")
        lines.append(f"- **Available:** {ram.get('available_gb', '?')} GB")
        if "percent_used" in ram:
            lines.append(f"- **Used:** {ram['percent_used']}%")
    lines.append("")

    # Ollama
    ollama = results.get("ollama", {})
    lines.append("## Ollama")
    lines.append(f"- **Status:** {ollama.get('status', 'unknown')}")
    lines.append(f"- **Version:** {ollama.get('version', 'unknown')}")
    if ollama.get("models_loaded"):
        lines.append("- **Loaded Models:**")
        for m in ollama["models_loaded"]:
            size_mb = m["size"] / (1024 * 1024)
            vram_mb = m["size_vram"] / (1024 * 1024)
            spill_flag = " ⚠️ SPILLING TO CPU" if m["spilling"] else " ✅ 100% GPU"
            lines.append(f"  - `{m['name']}`: {size_mb:.0f} MB total, {vram_mb:.0f} MB VRAM ({m['pct_gpu']}%){spill_flag}")
    else:
        lines.append("- **Loaded Models:** (none — cold start expected)")
    if ollama.get("available_models"):
        lines.append(f"- **Available Models:** {', '.join(ollama['available_models'])}")
    lines.append("")

    # Ollama env vars
    env_vars = results.get("ollama_env_vars", {})
    lines.append("## Ollama Environment Variables")
    for var, info in env_vars.items():
        status = "✅" if info["ok"] else "⚠️"
        lines.append(f"- {status} `{var}`: {info['actual']} (recommended: {info['recommended']})")
    lines.append("")

    # Pipeline config
    config = results.get("pipeline_config", {})
    lines.append("## Pipeline Configuration")
    for key, val in config.items():
        lines.append(f"- **{key}:** {val}")
    lines.append("")

    # Neo4j
    neo4j = results.get("neo4j_memory", {})
    lines.append("## Neo4j Memory")
    if neo4j.get("readable"):
        for k, v in neo4j.items():
            if k not in ("readable",):
                lines.append(f"- **{k}:** {v}")
    elif neo4j.get("note"):
        lines.append(f"- {neo4j['note']}")
    elif neo4j.get("error"):
        lines.append(f"- Error: {neo4j['error']}")
    lines.append("")

    return "\n".join(lines)


async def main():
    # Ensure output directory exists
    debug_dir = Path(__file__).resolve().parent.parent / "backend" / "debug_runs"
    debug_dir.mkdir(parents=True, exist_ok=True)

    # Fix Windows console encoding for Unicode
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    print("[*] Checking environment...\n")

    results = {}
    print("  [1/6] GPU...")
    results["gpu"] = check_gpu()

    print("  [2/6] System RAM...")
    results["system_ram"] = check_system_ram()

    print("  [3/6] Ollama...")
    results["ollama"] = await check_ollama()

    print("  [4/6] Ollama env vars...")
    results["ollama_env_vars"] = check_ollama_env_vars()

    print("  [5/6] Pipeline config...")
    results["pipeline_config"] = check_pipeline_config()

    print("  [6/6] Neo4j memory...")
    results["neo4j_memory"] = await check_neo4j_memory()

    # Generate report
    report = format_report(results)
    report_path = debug_dir / "ENV.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"\n[OK] Report saved to {report_path}")
    print(report)

    # Also save raw JSON
    json_path = debug_dir / "env_check.json"
    json_path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(f"[OK] Raw JSON saved to {json_path}")


if __name__ == "__main__":
    asyncio.run(main())
