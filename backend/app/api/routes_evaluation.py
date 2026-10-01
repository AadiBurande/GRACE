"""
Evaluation routes — run evaluation suite and retrieve results.

(Full implementation in Phase 8)
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


@router.post("/run")
async def run_evaluation() -> Dict[str, Any]:
    """Trigger the evaluation suite.

    (Full implementation in Phase 8)
    """
    raise HTTPException(
        status_code=501,
        detail="Evaluation endpoint will be implemented in Phase 8.",
    )


@router.get("/results")
async def get_evaluation_results() -> Dict[str, Any]:
    """Get the latest evaluation results.

    (Full implementation in Phase 8)
    """
    raise HTTPException(
        status_code=501,
        detail="Evaluation results will be implemented in Phase 8.",
    )
