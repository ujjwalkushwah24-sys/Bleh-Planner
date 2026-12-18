"""Safe validation and rollout helpers for the optional student model.

The student proposes only. Existing guards remain the single authority for
normalization, confirmation, execution, ownership, receipts, and undo.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..models import User
from . import guards


@dataclass
class CanaryGate:
    """Bound student canary traffic to 5% and at most 200 requests for 7 days."""
    started_at: datetime
    total_requests: int = 0
    student_requests: int = 0

    def allow(self, request_index: int | None = None, now: datetime | None = None) -> bool:
        current = now or datetime.now(timezone.utc)
        if current - self.started_at > timedelta(days=7) or self.total_requests >= 200:
            return False
        index = self.total_requests if request_index is None else request_index
        self.total_requests += 1
        allowed = self.student_requests < 10 and index % 20 == 0
        if allowed:
            self.student_requests += 1
        return allowed


def validate_student_proposal(
    db: Session,
    user_id: int,
    proposal: Any,
) -> dict[str, Any]:
    """Validate a student proposal read-only through the shared guard boundary."""
    if not isinstance(proposal, dict):
        return {"actions": [], "issues": ["Student returned a malformed proposal."], "rejected": True}
    user = db.get(User, user_id)
    if user is None:
        return {"actions": [], "issues": ["Student user was not found."], "rejected": True}
    checked = guards.preflight(db, user_id, user, proposal.get("actions"))
    return {
        "actions": checked["actions"],
        "issues": checked["issues"],
        "requires_confirmation": checked["requires_confirmation"],
        "rejected": not bool(checked["actions"]),
    }


def validate_student_for_user(
    db: Session,
    user: Any,
    proposal: Any,
) -> dict[str, Any]:
    """Validate a proposal with the authenticated user available to guards."""
    if not isinstance(proposal, dict):
        return {"actions": [], "issues": ["Student returned a malformed proposal."], "rejected": True}
    checked = guards.preflight(db, user.id, user, proposal.get("actions"))
    return {
        "actions": checked["actions"],
        "issues": checked["issues"],
        "requires_confirmation": checked["requires_confirmation"],
        "rejected": not bool(checked["actions"]),
    }
