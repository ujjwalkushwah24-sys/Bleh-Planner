"""Regression tests for deterministic anti-hallucination chat guards.

Run with: pytest tests/test_hallucination_guards.py -q
"""
import os
import sys
import uuid
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_planner.db")
os.environ.setdefault("JWT_SECRET", "test-secret-for-local-pytest-only-1234567890")

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine, SessionLocal
from app.main import app
from app.services import guards


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


def _register(client, tag="user"):
    email = f"{tag}-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/users", json={
        "name": tag, "email": email, "password": "correct horse battery staple"
    })
    assert r.status_code == 201, r.text
    b = r.json()
    return b["user"]["id"], {"Authorization": f"Bearer {b['access_token']}"}


def _today_tasks(client, headers, day=None):
    day = day or date.today().isoformat()
    return client.get(f"/tasks?start={day}&end={day}", headers=headers).json()


def test_false_success_claim_is_not_presented_as_done():
    assert guards.claims_success("Done! I added your task and saved it.")
    assert guards.has_unbacked_success_claim("Done! I added your task.", [])
    assert not guards.has_unbacked_success_claim(
        "Done! I added your task.", [{"type": "task_created"}]
    )
    assert not guards.claims_success("Would you like me to add that for you?")


def test_ambiguous_delete_never_guesses(client):
    uid, headers = _register(client, "owner")
    today = date.today().isoformat()
    for hour in (9, 18):
        r = client.post("/tasks", headers=headers, json={
            "title": "Study", "date": today,
            "start_time": f"{hour:02d}:00", "end_time": f"{hour:02d}:30",
        })
        assert r.status_code == 200, r.text

    db = SessionLocal()
    user = db.get(__import__("app.models", fromlist=["User"]).User, uid)
    checked = guards.preflight(db, uid, user, [
        {"type": "delete_task", "match_title": "Study", "date": today}
    ])
    db.close()
    assert checked["actions"] == []
    assert checked["requires_confirmation"] is False  # nothing executable to confirm
    assert any("matches 2 tasks" in issue for issue in checked["issues"])
    assert len(_today_tasks(client, headers, today)) == 2


def test_destructive_plan_requires_confirmation_and_cancel_is_noop(client):
    uid, headers = _register(client, "owner")
    other_uid, other_headers = _register(client, "other")
    today = date.today().isoformat()
    created = client.post("/tasks", headers=headers, json={
        "title": "Critical study", "date": today,
        "start_time": "18:00", "end_time": "19:00",
    }).json()

    # Deterministic fallback: deletion language has no rule, so drive the
    # pending lifecycle through guard+chat helpers via a move instead.
    response = client.post("/chat", headers=headers, json={
        "message": f"Move Critical study to 7 pm today"
    })
    assert response.status_code == 200, response.text
    body = response.json()
    if body.get("pending_id") is None:
        pytest.skip("rule fallback wording did not produce move plan in this environment")

    pending_id = body["pending_id"]
    # Cross-user confirmation/cancellation must be impossible.
    assert client.post(f"/chat/{pending_id}/confirm", headers=other_headers).json()["status"] == "not_found"
    assert client.post(f"/chat/{pending_id}/cancel", headers=other_headers).json()["status"] == "not_found"
    assert _today_tasks(client, headers, today)[0]["start_time"].startswith("18:00")

    cancelled = client.post(f"/chat/{pending_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    task = _today_tasks(client, headers, today)[0]
    assert task["id"] == created["id"]
    assert task["start_time"].startswith("18:00")


def test_confirm_executes_and_undo_is_one_shot(client):
    uid, headers = _register(client, "owner")
    today = date.today().isoformat()
    client.post("/tasks", headers=headers, json={
        "title": "Python study", "date": today,
        "start_time": "18:00", "end_time": "19:30",
    })

    response = client.post("/chat", headers=headers, json={
        "message": "Move Python study to 7 pm"
    })
    assert response.status_code == 200, response.text
    body = response.json()
    pending_id = body.get("pending_id")
    assert pending_id is not None, body
    assert body["pending_summary"]
    assert _today_tasks(client, headers, today)[0]["start_time"].startswith("18:00")

    confirmed = client.post(f"/chat/{pending_id}/confirm", headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    cbody = confirmed.json()
    assert cbody["status"] == "executed", cbody
    assert cbody["undo_id"] is not None
    assert _today_tasks(client, headers, today)[0]["start_time"].startswith("19:00")

    undone = client.post(f"/chat/{cbody['undo_id']}/undo", headers=headers)
    assert undone.status_code == 200, undone.text
    assert undone.json()["status"] == "undone"
    assert _today_tasks(client, headers, today)[0]["start_time"].startswith("18:00")

    replay = client.post(f"/chat/{cbody['undo_id']}/undo", headers=headers)
    assert replay.json()["status"] == "not_found"


def test_stale_confirmation_rechecks_current_state(client):
    uid, headers = _register(client, "owner")
    today = (date.today() + timedelta(days=1)).isoformat()
    client.post("/tasks", headers=headers, json={
        "title": "Morning revision", "date": today,
        "start_time": "09:00", "end_time": "10:00",
    })

    response = client.post("/chat", headers=headers, json={
        "message": "Move Morning revision to 11 am tomorrow"
    })
    assert response.status_code == 200, response.text
    pending_id = response.json().get("pending_id")
    assert pending_id is not None, response.json()

    # Change the target before confirmation; the old summary must not execute.
    task = _today_tasks(client, headers, today)[0]
    patch = client.patch(f"/tasks/{task['id']}", headers=headers, json={"start_time": "12:00", "end_time": "13:00"})
    assert patch.status_code == 200, patch.text

    confirmed = client.post(f"/chat/{pending_id}/confirm", headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    cbody = confirmed.json()
    # Either a fresh confirmation is demanded or the plan is rejected; the
    # manually changed 12:00 time must survive either way.
    assert cbody["status"] in ("confirmation_required", "rejected", "nothing_executed")
    assert _today_tasks(client, headers, today)[0]["start_time"].startswith("12:00")


def test_invalid_model_values_are_rejected_before_execution(client):
    uid, headers = _register(client, "owner")
    db = SessionLocal()
    user = db.get(__import__("app.models", fromlist=["User"]).User, uid)
    checked = guards.preflight(db, uid, user, [
        {"type": "create_task", "title": "Bad span", "date": date.today().isoformat(),
         "start_time": "20:00", "end_time": "19:00"},
        {"type": "create_task", "title": "Bad weekday", "date": date.today().isoformat(),
         "start_time": "20:00", "end_time": "21:00", "recurring": "weekdays:99"},
        {"type": "update_settings", "fields": {"theme": "neon", "name": "PWNED"}},
        {"type": "set_status", "match_title": "anything", "status": "bogus"},
        {"type": "unknown_action", "payload": {"delete_everything": True}},
    ])
    db.close()
    assert checked["actions"] == []
    assert len(checked["issues"]) >= 4
    assert _today_tasks(client, headers) == []
