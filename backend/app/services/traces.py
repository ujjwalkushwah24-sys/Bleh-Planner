"""Consent-gated verified teacher traces for private local training exports."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import TrainingTrace, User

TRACE_RETENTION_DAYS = 90
TRACE_CONSENT_VERSION = "2026-12-18-v1"
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_BEARER_RE = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
_SECRET_RE = re.compile(r"\b(?:sk|key|token|secret)[_-]?[A-Z0-9_-]{8,}\b", re.IGNORECASE)
_SENSITIVE_KEYS = {
    "password", "authorization", "api_key", "apikey", "access_token", "refresh_token",
    "jwt", "jwt_secret", "firebase_credentials_json", "private_key", "device_id",
}
_ID_KEYS = {"user_id": "user", "task_id": "task", "plan_id": "plan", "goal_id": "goal", "trace_id": "trace"}
_LIFECYCLE = {"pending", "rejected", "cancelled", "failed", "corrected", "successful", "undone", "nothing_undone"}


def _placeholder(kind: str, value: Any) -> str:
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:12]
    return f"{kind}_{digest}"


def _redact_value(value: Any, key: str | None = None) -> Any:
    lowered = key.lower() if key else ""
    if lowered in _SENSITIVE_KEYS or lowered.endswith("_credentials"):
        return "[REDACTED]"
    if lowered in _ID_KEYS:
        return _placeholder(_ID_KEYS[lowered], value)
    if lowered in {"email", "name", "display_name", "device_name"}:
        return _placeholder("person", value)
    if isinstance(value, dict):
        return {str(k): _redact_value(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(item, key) for item in value]
    if isinstance(value, str):
        value = _EMAIL_RE.sub("[EMAIL]", value)
        value = _BEARER_RE.sub("Bearer [REDACTED]", value)
        return _SECRET_RE.sub("[REDACTED]", value)
    return value


def redact_trace(trace: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic export-safe copy without mutating the source."""
    return _redact_value(trace)


def _eligible(payload: dict[str, Any], lifecycle_status: str) -> bool:
    return (
        lifecycle_status == "successful"
        and bool(payload.get("execution_receipt"))
        and payload.get("correction_status", "none") == "none"
    )


def record_verified_trace(db: Session, user_id: int, payload: dict[str, Any]) -> TrainingTrace | None:
    """Persist a lifecycle trace only for a currently opted-in user."""
    user = db.get(User, user_id)
    if user is None or not user.training_consent or not user.training_consent_version:
        return None
    lifecycle_status = str(payload.get("lifecycle_status", "failed"))
    if lifecycle_status not in _LIFECYCLE:
        lifecycle_status = "failed"
    now = datetime.now(timezone.utc)
    trace = TrainingTrace(
        user_id=user_id,
        request_payload={"request_text": payload.get("request_text", ""), "context": payload.get("context", {})},
        proposal_payload={
            "teacher_proposal": payload.get("teacher_proposal", {}),
            "validated_actions": payload.get("validated_actions", []),
            "confirmation_status": payload.get("confirmation_status", "unknown"),
        },
        outcome_payload={
            "execution_receipt": payload.get("execution_receipt", []),
            "correction_status": payload.get("correction_status", "none"),
            "outcome": payload.get("outcome", "unknown"),
        },
        provider=str(payload.get("provider", "unknown"))[:40],
        model=str(payload.get("model", "unknown"))[:120],
        latency_ms=payload.get("latency_ms"),
        lifecycle_status=lifecycle_status,
        eligible_for_training=_eligible(payload, lifecycle_status),
        consent_version=user.training_consent_version,
        created_at=now,
        expires_at=now + timedelta(days=TRACE_RETENTION_DAYS),
    )
    db.add(trace)
    db.commit()
    db.refresh(trace)
    return trace


def purge_expired_traces(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    traces = db.scalars(select(TrainingTrace).where(TrainingTrace.expires_at <= now)).all()
    count = len(traces)
    for trace in traces:
        db.delete(trace)
    if count:
        db.commit()
    return count


def delete_training_traces(db: Session, user_id: int) -> int:
    result = db.execute(delete(TrainingTrace).where(TrainingTrace.user_id == user_id))
    db.commit()
    return int(result.rowcount or 0)


def export_training_traces(db: Session, user_id: int, output_dir: str | Path) -> dict[str, Any]:
    """Write a private, redacted JSONL export and checksum manifest."""
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows = db.scalars(
        select(TrainingTrace).where(
            TrainingTrace.user_id == user_id,
            TrainingTrace.expires_at > datetime.now(timezone.utc),
        ).order_by(TrainingTrace.id)
    ).all()
    records = []
    for trace in rows:
        records.append(redact_trace({
            "trace_id": trace.id,
            "user_id": trace.user_id,
            "request_payload": trace.request_payload,
            "proposal_payload": trace.proposal_payload,
            "outcome_payload": trace.outcome_payload,
            "provider": trace.provider,
            "model": trace.model,
            "latency_ms": trace.latency_ms,
            "lifecycle_status": trace.lifecycle_status,
            "eligible_for_training": trace.eligible_for_training,
            "consent_version": trace.consent_version,
        }))
    data_path = output / f"training-traces-user-{user_id}.json"
    data_path.write_text(json.dumps(records, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    checksum = hashlib.sha256(data_path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1,
        "user_placeholder": _placeholder("user", user_id),
        "record_count": len(records),
        "sha256": checksum,
        "data_path": str(data_path),
    }
    manifest_path = output / f"training-traces-user-{user_id}.manifest.json"
    manifest["manifest_path"] = str(manifest_path)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
