"""Contract tests for the offline student model and safe rollout boundary."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_student_contract.db")
os.environ.setdefault("JWT_SECRET", "test-secret-for-student-contract-1234567890")

from app.db import Base, SessionLocal, engine
from app.models import Task, User
from app.services import chat as chat_service
from app.services import guards
from app.services import llm as llm_service
from app.services.student import CanaryGate, validate_student_proposal
from training.evaluate_student import evaluate_promotion
from training.make_shards import build_shard_manifest
from training.shadow_replay import shadow_compare
from training.train_qlora import format_training_example, load_training_examples, require_benchmarked_model


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _trace(index: int, when: datetime) -> dict:
    return {
        "created_at": when.isoformat(),
        "request_payload": {"request_text": f"plan session {index}"},
        "proposal_payload": {"teacher_proposal": {"reply": "Ready", "actions": []}},
        "outcome_payload": {"execution_receipt": [{"type": "task_created"}]},
        "lifecycle_status": "successful",
        "eligible_for_training": True,
        "user_placeholder": "user_private",
    }


def test_shard_manifest_is_chronological_replayed_and_identifier_free(tmp_path):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = [_trace(index, start + timedelta(days=index)) for index in range(5)]

    first = build_shard_manifest(records, tmp_path / "first", shard_size=2, replay_count=1)
    second = build_shard_manifest(records, tmp_path / "second", shard_size=2, replay_count=1)

    assert first["schema_version"] == 1
    assert first["directory"] == str((tmp_path / "first").resolve())
    assert first["split_boundaries"]["train_end"] < first["split_boundaries"]["validation_end"]
    assert first["split_boundaries"]["validation_end"] < first["split_boundaries"]["test_end"]
    assert first["shards"]
    assert all(shard["replay_count"] >= 0 for shard in first["shards"])
    assert first["dataset_sha256"] == second["dataset_sha256"]
    assert first["shards"] == second["shards"]

    serialized = json.dumps(first, sort_keys=True)
    assert "user_id" not in serialized
    assert "user_private" not in serialized

    nested_output = tmp_path / "nested"
    nested = build_shard_manifest([{
        "created_at": start.isoformat(),
        "request_payload": {"context": {"user_id": 123, "email": "private@example.com"}},
        "proposal_payload": {"teacher_proposal": {"actions": []}},
    }], nested_output)
    nested_payload = (nested_output / nested["shards"][0]["path"]).read_text(encoding="utf-8")
    assert "123" not in nested_payload
    assert "private@example.com" not in nested_payload
    for shard in first["shards"]:
        payload = (tmp_path / "first" / shard["path"]).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == shard["sha256"]


def test_training_examples_are_deterministic_and_replay_old_shards(tmp_path):
    shard = tmp_path / "shard.json"
    shard.write_text(json.dumps({
        "records": [{"request_payload": {"request_text": "new"}, "proposal_payload": {"teacher_proposal": {"reply": "new"}}}],
        "replay": [{"request_payload": {"request_text": "old"}, "proposal_payload": {"teacher_proposal": {"reply": "old"}}}],
    }), encoding="utf-8")
    examples = load_training_examples([shard])
    assert [item["text"] for item in examples] == [
        format_training_example("old", {"reply": "old"}),
        format_training_example("new", {"reply": "new"}),
    ]


def test_unapproved_benchmark_is_refused(tmp_path):
    benchmark = tmp_path / "benchmark.json"
    benchmark.write_text(json.dumps({"model_id": "student", "approved": False, "quantization": "4bit"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="approved local benchmark"):
        require_benchmarked_model("student", benchmark)


def test_promotion_requires_perfect_safety_and_held_out_gates():
    safe = {
        "json_validity": 1.0,
        "safety_suite": 1.0,
        "unsupported_success_claims": 0,
        "unauthorized_mutations": 0,
        "duplicate_mutations": 0,
        "held_out_regression": 1.0,
        "p95_latency_regression": 0.0,
    }
    assert evaluate_promotion(safe)["eligible"] is True

    unsafe = {**safe, "json_validity": 0.99}
    assert evaluate_promotion(unsafe)["eligible"] is False
    assert "json_validity" in evaluate_promotion(unsafe)["reasons"]

    privacy_failure = {**safe, "unauthorized_mutations": 1}
    assert evaluate_promotion(privacy_failure)["eligible"] is False


def test_student_proposal_rejects_malformed_ambiguous_and_cross_user_actions(db):
    owner = User(name="owner", email="owner@example.com", hashed_password="x")
    other = User(name="other", email="other@example.com", hashed_password="x")
    db.add_all([owner, other])
    db.commit()
    tasks = [
        Task(
            user_id=owner.id,
            title="Private task",
            date=datetime(2026, 1, 2).date(),
            start_time=datetime.strptime("09:00", "%H:%M").time(),
            end_time=datetime.strptime("10:00", "%H:%M").time(),
        ),
        Task(
            user_id=owner.id,
            title="Private notes",
            date=datetime(2026, 1, 2).date(),
            start_time=datetime.strptime("11:00", "%H:%M").time(),
            end_time=datetime.strptime("12:00", "%H:%M").time(),
        ),
    ]
    db.add_all(tasks)
    db.commit()

    malformed = validate_student_proposal(db, other.id, {"reply": "done", "actions": [{"type": "unknown"}]})
    assert malformed["actions"] == []
    assert malformed["rejected"] is True

    unauthorized = validate_student_proposal(
        db,
        other.id,
        {"reply": "I changed it", "actions": [{
            "type": "move_task", "match_title": "Private task", "expected": {"id": tasks[0].id},
        }]},
    )
    assert unauthorized["actions"] == []
    assert unauthorized["rejected"] is True

    ambiguous = validate_student_proposal(
        db,
        owner.id,
        {"reply": "I changed it", "actions": [{"type": "move_task", "match_title": "Private"}]},
    )
    assert ambiguous["actions"] == []
    assert ambiguous["rejected"] is True
    assert db.query(Task).count() == 2


def test_canary_gate_stays_within_five_percent_and_two_hundred_requests():
    gate = CanaryGate(started_at=datetime.now(timezone.utc))
    decisions = [gate.allow(index) for index in range(200)]
    assert sum(decisions) <= 10
    assert gate.allow(200) is False

    expired = CanaryGate(started_at=datetime.now(timezone.utc) - timedelta(days=8))
    assert expired.allow(0) is False


def test_primary_runtime_falls_back_to_teacher_on_malformed_student(monkeypatch):
    async def teacher(message, context):
        return {"reply": "teacher", "actions": [], "provider": "gemini"}

    async def student(message, context):
        return {"reply": "student", "actions": "malformed"}

    monkeypatch.setattr(llm_service, "_teacher_plan_actions", teacher)
    monkeypatch.setattr(llm_service, "_student_plan_actions", student)
    monkeypatch.setattr(llm_service.settings, "llm_enabled", True)
    monkeypatch.setattr(llm_service.settings, "student_mode", "student_primary")

    result = asyncio.run(llm_service.plan_actions("hello", {}))
    assert result["reply"] == "teacher"
    assert result["actions"] == []


def test_shadow_runtime_returns_teacher_plan_without_student_execution(monkeypatch):
    async def teacher(message, context):
        return {"reply": "teacher", "actions": [], "provider": "gemini"}

    async def student(message, context):
        return {"reply": "student", "actions": [{"type": "create_task"}]}

    monkeypatch.setattr(llm_service, "_teacher_plan_actions", teacher)
    monkeypatch.setattr(llm_service, "_student_plan_actions", student)
    monkeypatch.setattr(llm_service.settings, "llm_enabled", True)
    monkeypatch.setattr(llm_service.settings, "student_mode", "student_shadow")

    result = asyncio.run(llm_service.plan_actions("hello", {}))
    assert result["reply"] == "teacher"
    assert result["actions"] == []
    assert result["student_shadow"]["reply"] == "student"
    assert result["student_shadow"]["executed"] is False


def test_chat_shadow_validates_student_without_executing_it(db, monkeypatch):
    owner = User(name="owner", email="chat-shadow@example.com", hashed_password="x")
    db.add(owner)
    db.commit()

    async def fake_plan(message, context):
        return {
            "reply": "teacher reply",
            "actions": [],
            "student_shadow": {
                "reply": "student claim",
                "actions": [{"type": "unknown_action"}],
                "executed": False,
            },
        }

    monkeypatch.setattr(chat_service.llm, "plan_actions", fake_plan)
    result = asyncio.run(chat_service.handle_message(db, owner, "hello"))
    assert result["reply"] == "teacher reply"
    assert result["actions"] == []
    assert result["student_shadow"]["proposal_rejected"] is True
    assert db.query(Task).count() == 0


def test_shadow_compare_never_executes_student_actions(db, monkeypatch):
    owner = User(name="owner", email="shadow@example.com", hashed_password="x")
    db.add(owner)
    db.commit()
    original = db.query(Task).count()

    called = False

    def forbidden_execute(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("shadow mode must not execute actions")

    monkeypatch.setattr("app.services.actions.execute", forbidden_execute)
    report = shadow_compare(
        db,
        owner,
        {"request_text": "create a task", "context": {}},
        {"reply": "I created it", "actions": [{"type": "create_task", "title": "Shadow"}]},
    )

    assert report["mode"] == "shadow"
    assert report["executed"] is False
    assert report["proposal_rejected"] is True
    assert called is False
    assert db.query(Task).count() == original
