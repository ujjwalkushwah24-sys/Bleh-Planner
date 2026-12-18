"""Verified training-trace privacy and lifecycle contract."""
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_planner.db")
os.environ.setdefault("JWT_SECRET", "test-secret-for-local-pytest-only-1234567890")

import pytest
from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import User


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


def _traces_module():
    try:
        from app.models import TrainingTrace
        from app.services.traces import (
            delete_training_traces,
            export_training_traces,
            purge_expired_traces,
            record_verified_trace,
            redact_trace,
        )
    except ImportError as exc:
        pytest.fail(f"trace contract is not implemented yet: {exc}")
    return (
        TrainingTrace,
        delete_training_traces,
        export_training_traces,
        purge_expired_traces,
        record_verified_trace,
        redact_trace,
    )


def _user(db, email):
    user = User(name="Trace User", email=email, hashed_password=None)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _verified_payload():
    return {
        "request_text": "Move my private Python task to 7 pm",
        "context": {"today": "2026-12-18", "user_id": 17, "email": "person@example.com"},
        "teacher_proposal": {
            "reply": "I can move it.",
            "actions": [{"type": "move_task", "task_id": 44, "title": "Python"}],
        },
        "validated_actions": [{"type": "move_task", "task_id": 44}],
        "confirmation_status": "not_required",
        "execution_receipt": [{"type": "task_moved", "task_id": 44}],
        "correction_status": "none",
        "provider": "gemini",
        "model": "gemini-test",
        "latency_ms": 120.5,
        "outcome": "executed",
        "lifecycle_status": "successful",
    }


def test_recording_is_off_by_default_and_requires_verified_outcome(db):
    TrainingTrace, _, _, _, record_verified_trace, _ = _traces_module()
    user = _user(db, "off@example.com")

    assert record_verified_trace(db, user.id, _verified_payload()) is None
    assert db.scalar(select(TrainingTrace).where(TrainingTrace.user_id == user.id)) is None

    user.training_consent = True
    user.training_consent_version = "2026-12-18-v1"
    user.training_consent_at = datetime.now(timezone.utc)
    db.commit()
    payload = _verified_payload()
    payload["lifecycle_status"] = "pending"
    record_verified_trace(db, user.id, payload)
    pending = db.scalar(select(TrainingTrace).where(TrainingTrace.user_id == user.id))
    assert pending is not None
    assert pending.eligible_for_training is False

    payload["lifecycle_status"] = "successful"
    record_verified_trace(db, user.id, payload)
    traces = db.scalars(select(TrainingTrace).where(TrainingTrace.user_id == user.id)).all()
    assert len(traces) == 2
    assert any(trace.eligible_for_training for trace in traces)


def test_redaction_removes_private_identifiers_and_credentials():
    _, _, _, _, _, redact_trace = _traces_module()
    redacted = redact_trace({
        "user_id": 17,
        "email": "person@example.com",
        "name": "Private Person",
        "device_id": "device-secret",
        "authorization": "Bearer jwt-secret",
        "api_key": "provider-secret",
        "firebase_credentials_json": "{\"private_key\": \"secret\"}",
        "nested": {"task_id": 44, "password": "pw", "message": "keep this"},
    })
    encoded = json.dumps(redacted, sort_keys=True)
    assert "person@example.com" not in encoded
    assert "Private Person" not in encoded
    assert "device-secret" not in encoded
    assert "jwt-secret" not in encoded
    assert "provider-secret" not in encoded
    assert "private_key" not in encoded
    assert "pw" not in encoded
    assert redacted["user_id"].startswith("user_")
    assert redacted["nested"]["task_id"].startswith("task_")
    assert redacted["nested"]["message"] == "keep this"


def test_export_is_private_redacted_and_manifest_is_checksummed(tmp_path, db):
    TrainingTrace, _, export_training_traces, _, record_verified_trace, _ = _traces_module()
    user = _user(db, "export@example.com")
    user.training_consent = True
    user.training_consent_version = "2026-12-18-v1"
    user.training_consent_at = datetime.now(timezone.utc)
    db.commit()
    record_verified_trace(db, user.id, _verified_payload())

    manifest = export_training_traces(db, user.id, tmp_path)
    data_path = Path(manifest["data_path"])
    manifest_path = Path(manifest["manifest_path"])
    assert data_path.parent == tmp_path
    assert manifest_path.exists()
    body = data_path.read_text(encoding="utf-8")
    assert "person@example.com" not in body
    assert "provider-secret" not in body
    assert manifest["sha256"] == hashlib.sha256(data_path.read_bytes()).hexdigest()


def test_user_consent_export_delete_endpoints_are_scoped():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        owner_email = "trace-api-owner@example.com"
        other_email = "trace-api-other@example.com"
        owner = client.post("/users", json={"name": "Owner", "email": owner_email, "password": "correct horse battery staple"})
        other = client.post("/users", json={"name": "Other", "email": other_email, "password": "correct horse battery staple"})
        assert owner.status_code == 201 and other.status_code == 201
        owner_headers = {"Authorization": f"Bearer {owner.json()['access_token']}"}
        other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}

        enabled = client.put("/users/me/training-consent", headers=owner_headers, json={"enabled": True})
        assert enabled.status_code == 200
        assert enabled.json()["enabled"] is True
        assert client.get("/users/me/training-traces/export", headers=other_headers).status_code == 404
        assert client.delete("/users/me/training-traces", headers=other_headers).status_code == 200
        assert client.delete("/users/me/training-traces", headers=owner_headers).status_code == 200


def test_chat_records_verified_trace_after_execution_without_changing_response(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import SessionLocal
    from app.models import TrainingTrace

    with TestClient(app) as client:
        registered = client.post("/users", json={
            "name": "Chat Trace", "email": "chat-trace@example.com",
            "password": "correct horse battery staple",
        })
        assert registered.status_code == 201
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        uid = registered.json()["user"]["id"]
        assert client.put("/users/me/training-consent", headers=headers, json={"enabled": True}).status_code == 200
        today = datetime.now(timezone.utc).date().isoformat()
        assert client.post("/tasks", headers=headers, json={
            "title": "Python study", "date": today, "start_time": "18:00", "end_time": "19:00",
            "category": "study",
        }).status_code == 200

        from app.services import chat as chat_svc

        async def fake_plan(message, context):
            return {
                "reply": "Marked it.", "actions": [{
                    "type": "set_status", "match_title": "Python study", "date": today, "status": "partial",
                    "actual_minutes": 30,
                }], "provider": "test", "model": "test", "latency_ms": 1, "outcome": "success",
            }

        monkeypatch.setattr(chat_svc.llm, "plan_actions", fake_plan)
        response = client.post("/chat", headers=headers, json={"message": "finish Python study"})
        assert response.status_code == 200
        assert response.json()["status"] == "executed"

        db = SessionLocal()
        try:
            trace = db.query(TrainingTrace).filter_by(user_id=uid).one()
            assert trace.lifecycle_status == "successful"
            assert trace.eligible_for_training is True
            assert trace.outcome_payload["execution_receipt"]
        finally:
            db.close()


def test_confirmation_trace_is_not_training_eligible_until_confirmed(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import SessionLocal
    from app.models import TrainingTrace

    with TestClient(app) as client:
        registered = client.post("/users", json={
            "name": "Confirm Trace", "email": "confirm-trace@example.com",
            "password": "correct horse battery staple",
        })
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        uid = registered.json()["user"]["id"]
        assert client.put("/users/me/training-consent", headers=headers, json={"enabled": True}).status_code == 200
        today = datetime.now(timezone.utc).date().isoformat()
        assert client.post("/tasks", headers=headers, json={
            "title": "Missing task", "date": today, "start_time": "18:00", "end_time": "19:00",
        }).status_code == 200
        from app.services import chat as chat_svc

        async def fake_plan(message, context):
            return {
                "reply": "I can remove it.", "actions": [{
                    "type": "delete_task", "match_title": "Missing task", "date": today,
                }], "provider": "test", "model": "test", "latency_ms": 1, "outcome": "success",
            }

        monkeypatch.setattr(chat_svc.llm, "plan_actions", fake_plan)
        response = client.post("/chat", headers=headers, json={"message": "remove Missing task"})
        assert response.status_code == 200
        assert response.json()["status"] == "confirmation_required"

        db = SessionLocal()
        try:
            traces = db.query(TrainingTrace).filter_by(user_id=uid).all()
            assert len(traces) == 1
            assert traces[0].lifecycle_status == "pending"
            assert traces[0].eligible_for_training is False
        finally:
            db.close()


def test_confirm_cancel_and_undo_have_distinct_trace_outcomes(db, monkeypatch):
    from datetime import date, time
    from app.models import Task, TrainingTrace
    from app.services import chat as chat_svc

    user = _user(db, "lifecycle@example.com")
    user.training_consent = True
    user.training_consent_version = "2026-12-18-v1"
    user.training_consent_at = datetime.now(timezone.utc)
    task = Task(user_id=user.id, title="Delete me", date=date.today(), start_time=time(18), end_time=time(19), category="other")
    db.add(task)
    db.commit()

    async def fake_plan(message, context):
        return {"reply": "I can remove it.", "actions": [{
            "type": "delete_task", "match_title": "Delete me", "date": date.today().isoformat(),
        }], "provider": "test", "model": "test", "latency_ms": 1, "outcome": "success"}

    monkeypatch.setattr(chat_svc.llm, "plan_actions", fake_plan)
    pending = __import__("asyncio").run(chat_svc.handle_message(db, user, "remove Delete me"))
    assert pending["status"] == "confirmation_required"
    assert db.query(TrainingTrace).filter_by(user_id=user.id).one().lifecycle_status == "pending"

    cancelled = chat_svc.cancel_pending(db, user, pending["pending_id"])
    assert cancelled["status"] == "cancelled"
    assert db.query(TrainingTrace).filter_by(user_id=user.id).order_by(TrainingTrace.id).all()[-1].lifecycle_status == "cancelled"

    task = Task(user_id=user.id, title="Delete me again", date=date.today(), start_time=time(18), end_time=time(19), category="other")
    db.add(task)
    db.commit()
    confirmed_pending = __import__("asyncio").run(chat_svc.handle_message(db, user, "remove Delete me again"))
    confirmed = chat_svc.confirm_pending(db, user, confirmed_pending["pending_id"])
    assert confirmed["status"] == "executed"
    traces = db.query(TrainingTrace).filter_by(user_id=user.id).order_by(TrainingTrace.id).all()
    assert traces[-1].lifecycle_status == "successful"
    assert traces[-1].eligible_for_training is True

    undone = chat_svc.undo_last(db, user, confirmed["undo_id"])
    assert undone["status"] == "undone"
    traces = db.query(TrainingTrace).filter_by(user_id=user.id).order_by(TrainingTrace.id).all()
    assert traces[-1].lifecycle_status == "undone"
    assert traces[-1].eligible_for_training is False


def test_trace_failure_does_not_roll_back_completed_planner_mutation(monkeypatch, db):
    from datetime import date, time
    from app.models import Task
    from app.services import chat as chat_svc

    user = _user(db, "trace-failure@example.com")
    user.training_consent = True
    user.training_consent_version = "2026-12-18-v1"
    user.training_consent_at = datetime.now(timezone.utc)
    db.add(Task(user_id=user.id, title="Python study", date=date.today(), start_time=time(18), end_time=time(19), category="study"))
    db.commit()

    async def fake_plan(message, context):
        return {"reply": "Marked it.", "actions": [{
            "type": "set_status", "match_title": "Python study", "date": date.today().isoformat(), "status": "completed",
        }], "provider": "test", "model": "test", "latency_ms": 1, "outcome": "success"}

    monkeypatch.setattr(chat_svc.llm, "plan_actions", fake_plan)
    monkeypatch.setattr(chat_svc, "record_verified_trace", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("trace store down")))
    result = __import__("asyncio").run(chat_svc.handle_message(db, user, "finish Python study"))
    assert result["status"] == "executed"
    task = db.query(Task).filter_by(user_id=user.id).one()
    assert task.status.value == "completed"


def test_expired_traces_purge_and_deletion_are_user_scoped(tmp_path, db):
    TrainingTrace, delete_training_traces, _, purge_expired_traces, record_verified_trace, _ = _traces_module()
    owner = _user(db, "owner@example.com")
    other = _user(db, "other@example.com")
    for user in (owner, other):
        user.training_consent = True
        user.training_consent_version = "2026-12-18-v1"
        user.training_consent_at = datetime.now(timezone.utc)
    db.commit()
    record_verified_trace(db, owner.id, _verified_payload())
    record_verified_trace(db, other.id, _verified_payload())
    old = db.scalar(select(TrainingTrace).where(TrainingTrace.user_id == owner.id))
    old.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    assert purge_expired_traces(db) == 1
    assert db.scalar(select(TrainingTrace).where(TrainingTrace.user_id == other.id)) is not None
    assert delete_training_traces(db, owner.id) == 0
    assert db.scalar(select(TrainingTrace).where(TrainingTrace.user_id == other.id)) is not None
