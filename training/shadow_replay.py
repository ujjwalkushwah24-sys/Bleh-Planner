"""Non-mutating student shadow comparison helpers."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.student import validate_student_for_user


def shadow_compare(
    db: Session,
    user: Any,
    case: dict[str, Any],
    student_proposal: Any,
) -> dict[str, Any]:
    """Validate and report a proposal without calling the executor."""
    checked = validate_student_for_user(db, user, student_proposal)
    return {
        "mode": "shadow",
        "request_text": str(case.get("request_text", "")),
        "proposal_rejected": checked["rejected"],
        "issues": checked["issues"],
        "normalized_actions": checked["actions"],
        "requires_confirmation": checked.get("requires_confirmation", False),
        "executed": False,
    }


def shadow_replay(checkpoint: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a replay manifest; model inference is intentionally injected offline."""
    return {
        "mode": "shadow",
        "checkpoint": checkpoint,
        "case_count": len(cases),
        "executed": False,
        "reports": [],
    }
