import httpx

try:
    r = httpx.post(
        "http://localhost:11434/api/generate",
        json={"model": "qwen2.5:7b", "prompt": "test", "format": "json"},
        timeout=10.0
    )
    print("Status:", r.status_code)
    print("Response:", r.text[:200])
except Exception as e:
    print("Error:", e)
