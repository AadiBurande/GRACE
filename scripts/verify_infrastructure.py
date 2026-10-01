"""
Infrastructure verification script — Phase 1 acceptance test.

Checks that all services (Neo4j, ChromaDB, Ollama) are reachable
and the FastAPI server is running. Run after:
    docker compose up -d
    uvicorn app.main:app --reload
"""

import asyncio
import sys
from pathlib import Path

import httpx

# Add backend to path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(backend_dir))


async def check_fastapi(base_url: str = "http://localhost:8000") -> bool:
    """Check if the FastAPI server is running."""
    print("\n🔍 Checking FastAPI server...")
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{base_url}/health", timeout=10.0)
            if response.status_code == 200:
                data = response.json()
                print(f"   ✅ API server: {data.get('status', 'unknown')}")
                components = data.get("components", {})
                for name, status in components.items():
                    emoji = "✅" if status.get("status") == "healthy" else "⚠️"
                    print(f"   {emoji} {name}: {status.get('status', 'unknown')}")
                return True
            else:
                print(f"   ❌ API returned status {response.status_code}")
                return False
    except httpx.ConnectError:
        print("   ❌ Cannot connect to API server at", base_url)
        print("      → Run: cd backend && uvicorn app.main:app --reload")
        return False


async def check_neo4j(uri: str = "bolt://localhost:7687") -> bool:
    """Check if Neo4j is reachable."""
    print("\n🔍 Checking Neo4j...")
    try:
        from neo4j import AsyncGraphDatabase
        driver = AsyncGraphDatabase.driver(
            uri, auth=("neo4j", "graphrag_dev_2024")
        )
        await driver.verify_connectivity()
        await driver.close()
        print(f"   ✅ Neo4j is reachable at {uri}")
        return True
    except Exception as e:
        print(f"   ❌ Neo4j unavailable: {e}")
        print("      → Run: docker compose up -d")
        return False


async def check_chromadb() -> bool:
    """Check if ChromaDB can initialize."""
    print("\n🔍 Checking ChromaDB...")
    try:
        import chromadb
        client = chromadb.PersistentClient(path="./data/chroma")
        collections = client.list_collections()
        print(f"   ✅ ChromaDB initialized ({len(collections)} collections)")
        return True
    except Exception as e:
        print(f"   ❌ ChromaDB error: {e}")
        return False


async def check_ollama(base_url: str = "http://localhost:11434") -> bool:
    """Check if Ollama is running and models are available."""
    print("\n🔍 Checking Ollama...")
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{base_url}/api/tags", timeout=10.0)
            if response.status_code == 200:
                models = response.json().get("models", [])
                model_names = [m.get("name", "") for m in models]
                print(f"   ✅ Ollama is running ({len(models)} models available)")
                for name in model_names[:5]:
                    print(f"      • {name}")
                if len(model_names) > 5:
                    print(f"      ... and {len(model_names) - 5} more")
                return True
            else:
                print(f"   ❌ Ollama returned status {response.status_code}")
                return False
    except httpx.ConnectError:
        print(f"   ❌ Cannot connect to Ollama at {base_url}")
        print("      → Run: ollama serve")
        return False


async def test_llm_roundtrip(base_url: str = "http://localhost:8000") -> bool:
    """Test a real LLM completion via the /test-llm endpoint.

    NOTE: First call can take 60-120s while Ollama loads the model into VRAM.
    Subsequent calls are fast. Timeout is set to 180s to handle cold starts.
    """
    print("\n🔍 Testing LLM round-trip (may take 60-120s on first call — model cold start)...")
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{base_url}/test-llm",
                json={"prompt": "Say 'hello' and nothing else."},
                timeout=180.0,  # 3 min — handles model cold start
            )
            if response.status_code == 200:
                data = response.json()
                print(f"   ✅ LLM responded via {data.get('provider', 'unknown')}")
                print(f"      Model: {data.get('model', 'unknown')}")
                response_text = data.get("response", "")[:100]
                print(f"      Response: {response_text}")
                return True
            else:
                print(f"   ❌ /test-llm returned status {response.status_code}")
                try:
                    detail = response.json().get("detail", response.text)
                except Exception:
                    detail = response.text
                print(f"      Detail: {detail}")
                return False
    except httpx.ConnectError:
        print("   ❌ Cannot connect to API server")
        return False
    except httpx.ReadTimeout:
        print("   ❌ Request timed out after 180s — Ollama may be overloaded or model not loaded")
        print("      Try: ollama run llama3.1:8b (to pre-load the model)")
        return False
    except Exception as e:
        print(f"   ❌ {type(e).__name__}: {e!r}")
        return False


async def main() -> None:
    """Run all infrastructure checks."""
    print("=" * 60)
    print("  Multimodal Agentic GraphRAG — Infrastructure Verification")
    print("=" * 60)

    results = {
        "Neo4j": await check_neo4j(),
        "ChromaDB": await check_chromadb(),
        "Ollama": await check_ollama(),
        "FastAPI": await check_fastapi(),
    }

    # Only test LLM if API is up
    if results["FastAPI"] and results["Ollama"]:
        results["LLM Round-trip"] = await test_llm_roundtrip()

    # Summary
    print("\n" + "=" * 60)
    print("  VERIFICATION SUMMARY")
    print("=" * 60)
    all_passed = True
    for name, passed in results.items():
        emoji = "✅" if passed else "❌"
        status = "PASS" if passed else "FAIL"
        print(f"  {emoji} {name}: {status}")
        if not passed:
            all_passed = False

    print()
    if all_passed:
        print("  🎉 All checks passed! Phase 1 infrastructure is ready.")
    else:
        print("  ⚠️  Some checks failed. See details above.")
    print("=" * 60)

    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    asyncio.run(main())
