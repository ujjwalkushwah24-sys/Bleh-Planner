"""Authenticated end-to-end API tests.

The LLM is disabled so chat deterministically exercises the offline
rule-fallback path, which must remain available if Ollama is down.
"""
import os
import sys
import uuid
from datetime import date, time, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_planner.db")
os.environ.setdefault("JWT_SECRET", "test-secret-for-local-pytest-only-1234567890")

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import Category, Status, Task


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


def auth(client, suffix=None):
    suffix = suffix or uuid.uuid4().hex[:8]
    email = f"user-{suffix}@example.com"
    response = client.post(
        "/users",
        json={"name": "Test User", "email": email, "password": "correct horse battery staple"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}, email


def test_registration_login_and_unauthorized_access(client):
    uid, headers, email = auth(client)
    assert uid > 0

    login = client.post("/users/login", json={"email": email, "password": "correct horse battery staple"})
    assert login.status_code == 200
    assert login.json()["user"]["id"] == uid

    bad_login = client.post("/users/login", json={"email": email, "password": "wrong password"})
    assert bad_login.status_code == 401

    me = client.get("/users/me", headers=headers)
    assert me.status_code == 200 and me.json()["email"] == email

    today = date.today().isoformat()
    assert client.get(f"/tasks?start={today}&end={today}").status_code == 401


def test_task_crud_recurrence_and_ownership(client):
    uid, headers, _ = auth(client, "owner")
    _, other_headers, _ = auth(client, "other")
    today = date.today().isoformat()

    created = client.post(
        "/tasks",
        headers=headers,
        json={
            "title": "Python study",
            "date": today,
            "start_time": "18:00",
            "end_time": "19:30",
            "category": "study",
            "recurring": "weekly",
        },
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["id"]

    tasks = client.get(
        f"/tasks?start={today}&end={(date.today() + timedelta(days=30)).isoformat()}",
        headers=headers,
    ).json()
    assert len(tasks) >= 4

    # Another authenticated user cannot read the owner's tasks or mutate them.
    assert client.patch(
        f"/tasks/{task_id}", headers=other_headers, json={"status": "skipped"}
    ).status_code == 404
    assert client.delete(f"/tasks/{task_id}", headers=other_headers).status_code == 404

    updated = client.patch(
        f"/tasks/{task_id}", headers=headers, json={"status": "completed", "actual_minutes": 85}
    )
    assert updated.json()["status"] == "completed"
    assert client.delete(f"/tasks/{task_id}", headers=headers).status_code == 200


def test_chat_goal_and_partial_status(client):
    uid, headers, _ = auth(client)
    today = date.today().isoformat()
    client.post(
        "/tasks",
        headers=headers,
        json={
            "title": "Python study",
            "date": today,
            "start_time": "18:00",
            "end_time": "19:30",
            "category": "study",
        },
    )

    goal_response = client.post("/chat", headers=headers, json={"message": "I want to gain weight"})
    assert goal_response.status_code == 200
    assert "gain weight" in goal_response.json()["reply"].lower()
    goals = client.get("/goals", headers=headers).json()
    assert any("gain weight" in goal["title"].lower() for goal in goals)

    partial_response = client.post(
        "/chat", headers=headers, json={"message": "I only studied for 30 minutes today"}
    )
    assert partial_response.status_code == 200
    task = client.get(f"/tasks?start={today}&end={today}", headers=headers).json()[0]
    assert task["status"] == "partial"
    assert task["actual_minutes"] == 30


def test_chat_add_task_and_cross_user_rejection(client):
    uid, headers, _ = auth(client, "chat-owner")
    _, other_headers, _ = auth(client, "chat-other")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    response = client.post(
        "/chat", headers=headers, json={"user_id": uid, "message": "Add DSA revision at 7 pm tomorrow"}
    )
    assert response.status_code == 200
    tasks = client.get(f"/tasks?start={tomorrow}&end={tomorrow}", headers=headers).json()
    assert tasks and tasks[0]["category"] == "study"

    forged = client.post(
        "/chat", headers=other_headers, json={"user_id": uid, "message": "Add forged task at 7 pm"}
    )
    assert forged.status_code == 403


def test_dashboard_ml_and_proactive_check_ins(client):
    uid, headers, _ = auth(client)
    db = SessionLocal()
    for offset in range(14):
        db.add(
            Task(
                user_id=uid,
                title=f"Study {offset}",
                date=date.today() - timedelta(days=offset),
                start_time=time(18, 0),
                end_time=time(19, 30),
                category=Category.study,
                status=Status.completed if offset % 3 else Status.skipped,
            )
        )
    # Ended one minute ago (today): qualifies for a check-in at any hour,
    # unlike a fixed morning slot which flakes before 07:00.
    from datetime import datetime, timedelta as _td

    _end_dt = datetime.now() - _td(minutes=1)
    _end = _end_dt.time() if _end_dt.date() == date.today() else time(0, 0)
    db.add(
        Task(
            user_id=uid,
            title="Finished pending session",
            date=date.today(),
            start_time=time(0, 0),
            end_time=_end,
            category=Category.study,
            status=Status.pending,
        )
    )
    db.commit()
    db.close()

    dashboard = client.get(f"/dashboard/{uid}", headers=headers)
    assert dashboard.status_code == 200
    body = dashboard.json()
    assert len(body["weekly"]) == 7
    assert len(body["monthly"]) == 30
    assert 0 <= body["completion_percent"] <= 100
    assert body["insights"] and body["ai_summary"]

    first = client.get("/check-ins", headers=headers)
    assert first.status_code == 200
    items = first.json()["check_ins"]
    assert len(items) == 1
    # Peek must NOT consume: a second fetch returns the same check-in
    # (this is the fix for a notification lost on a failed first tick).
    second = client.get("/check-ins", headers=headers)
    assert second.json()["check_ins"] == items
    ack = client.post(
        "/check-ins/ack", headers=headers,
        json={"task_id": items[0]["task_id"], "date": items[0]["date"]},
    )
    assert ack.status_code == 200 and ack.json()["ok"] is True
    assert client.get("/check-ins", headers=headers).json()["check_ins"] == []
    # Idempotent: acking again is still a success, no duplicate marker.
    again = client.post(
        "/check-ins/ack", headers=headers,
        json={"task_id": items[0]["task_id"], "date": items[0]["date"]},
    )
    assert again.status_code == 200
    # Another user cannot ack (or consume) someone else's check-in.
    _, other_headers, _ = auth(client)
    foreign = client.post(
        "/check-ins/ack", headers=other_headers,
        json={"task_id": items[0]["task_id"], "date": items[0]["date"]},
    )
    assert foreign.status_code == 404


def test_dashboard_empty_user(client):
    uid, headers, _ = auth(client)
    body = client.get(f"/dashboard/{uid}", headers=headers).json()
    assert body["completion_percent"] == 0
    assert len(body["monthly"]) == 30
