import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import httpx
import json

system_prompt = (
    "You are a strict evidence quality assessor for a financial research system. "
    "Your job is to judge whether retrieved evidence ACTUALLY answers the sub-question. "
    "Use this scoring rubric:\n"
    "  0.0-0.2: Irrelevant or empty.\n"
    "  0.2-0.5: Mentions the topic or company generally, but lacks concrete specifics.\n"
    "  0.6-0.75: Substantially answers with specific mechanisms, named entities, or facts.\n"
    "  0.8-1.0: Thoroughly answers the question with comprehensive details.\n"
    "If the evidence lists concrete risks (such as foundries, capacity, decommitments, supplier concentration), score >= 0.75.\n"
    "Respond with ONLY a JSON object with keys: score (float), justification (string), suggested_tool (string or null)."
)

sub_question = "What risk factors did NVIDIA disclose about supply chain concentration?"
evidence = """Found relevant chunks:
  [1] DOC-NVDA-10-K-2025 | Preamble | page 1
      Form 10-K completely and with the understanding that our actual future results may be materially different from what we expect. We hereby qualify our disclosures.
"""

prompt = f"""Evaluate whether the following evidence answers the sub-question.

Sub-question: {sub_question}
Evidence retrieved:
---
{evidence}
---

Output format example:
{{"score": 0.85, "justification": "Evidence specifically lists NVIDIA's disclosed supply chain risk factors including foundry failure, lack of guaranteed supply, and supplier concentration.", "suggested_tool": null}}

Respond with ONLY valid JSON:"""

payload = {
    "model": "qwen2.5:7b",
    "prompt": prompt,
    "system": system_prompt,
    "stream": False,
    "format": "json",
    "options": {"temperature": 0.0, "num_predict": 256, "num_ctx": 3072}
}

r = httpx.post("http://localhost:11434/api/generate", json=payload, timeout=60.0)
print("Status:", r.status_code)
print("Response:", r.json().get("response"))
