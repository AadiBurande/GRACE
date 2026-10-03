"""
Process-wide LLM call statistics — what the model comparison measures.

Providers record every call here: generation tokens and time (tokens/sec),
and whether output that had to be JSON parsed on the first try, needed
repair or a retry, or failed. The evaluation runner snapshots the counters
before and after each question and stores the difference with the record.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Dict


@dataclass
class LLMStats:
    generate_calls: int = 0
    prompt_tokens: int = 0
    prompt_seconds: float = 0.0
    output_tokens: int = 0
    output_seconds: float = 0.0
    truncated: int = 0            # generations cut off at the token limit (answer may be incomplete)
    # JSON expected from the model (structured outputs and JSON parsed from free text)
    json_calls: int = 0
    json_ok_first_try: int = 0
    json_repaired: int = 0        # parsed only after deterministic repair (no extra LLM call)
    json_retried_ok: int = 0      # needed a second LLM call
    json_failed: int = 0          # never produced valid JSON

    def as_dict(self) -> Dict[str, float]:
        return asdict(self)


STATS = LLMStats()


def snapshot() -> Dict[str, float]:
    return STATS.as_dict()


def diff(before: Dict[str, float], after: Dict[str, float]) -> Dict[str, float]:
    return {k: round(after[k] - before.get(k, 0), 3) for k in after}


def record_generation(prompt_tokens: int = 0, prompt_seconds: float = 0.0,
                      output_tokens: int = 0, output_seconds: float = 0.0, truncated: bool = False) -> None:
    STATS.generate_calls += 1
    STATS.truncated += int(truncated)
    STATS.prompt_tokens += prompt_tokens
    STATS.prompt_seconds += prompt_seconds
    STATS.output_tokens += output_tokens
    STATS.output_seconds += output_seconds


def record_json(outcome: str) -> None:
    """outcome: ok | repaired | retried_ok | failed — one call per JSON-producing request."""
    STATS.json_calls += 1
    if outcome == "ok":
        STATS.json_ok_first_try += 1
    elif outcome == "repaired":
        STATS.json_repaired += 1
    elif outcome == "retried_ok":
        STATS.json_retried_ok += 1
    else:
        STATS.json_failed += 1


def reset() -> None:
    for f in fields(LLMStats):
        setattr(STATS, f.name, f.default)


def summarize(totals: Dict[str, float]) -> Dict[str, float | None]:
    """Rates from summed counters: valid-JSON rate (first try), tokens/sec."""
    jc = totals.get("json_calls", 0) or 0
    out_s = totals.get("output_seconds", 0) or 0
    pr_s = totals.get("prompt_seconds", 0) or 0
    return {
        "json_valid_first_try_rate": round(totals.get("json_ok_first_try", 0) / jc, 3) if jc else None,
        "json_valid_eventually_rate": round((jc - totals.get("json_failed", 0)) / jc, 3) if jc else None,
        "output_tokens_per_s": round(totals.get("output_tokens", 0) / out_s, 1) if out_s else None,
        "prompt_tokens_per_s": round(totals.get("prompt_tokens", 0) / pr_s, 1) if pr_s else None,
        "llm_calls": totals.get("generate_calls", 0),
        "truncated_generations": totals.get("truncated", 0),
    }
