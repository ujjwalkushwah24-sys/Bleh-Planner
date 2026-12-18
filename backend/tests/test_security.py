"""Security regression tests: every attack from the 2026-12-12 audit must
stay fixed. Run with: pytest tests/test_security.py -q
"""
import base64
import hashlib
import hmac
import json
import os
import sys
import uuid
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_planner.db")
os.environ.setdefault("JWT_SECRET", "test-secret-for-local-pytest-only-1234567890")

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app
from app.services import actions as act_svc
from app.services import guards as guard_svc


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


def _register(client, tag):
    email = f"{tag}-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/users", json={"name": tag, "email": email,
                                    "password": "correct horse battery staple"})
    assert r.status_code == 201, r.text
    b = r.json()
    return b["user"]["id"], {"Authorization": f"Bearer {b['access_token']}"}, email


def test_idor_and_auth(client):
    vid, vh, _ = _register(client, "victim")
    aid, ah, _ = _register(client, "attacker")
    today = date.today().isoformat()
    task = client.post("/tasks", headers=vh, json={
        "title": "Secret", "date": today, "start_time": "18:00", "end_time": "19:00"}).json()

    assert client.get(f"/dashboard/{vid}").status_code == 401
    assert client.get(f"/dashboard/{vid}", headers=ah).status_code == 403
    assert client.get(f"/users/{vid}", headers=ah).status_code == 403
    assert client.patch(f"/users/{vid}", headers=ah, json={"theme": "x"}).status_code == 403
    assert client.patch(f"/tasks/{task['id']}", headers=ah, json={"status": "skipped"}).status_code == 404
    assert client.delete(f"/tasks/{task['id']}", headers=ah).status_code == 404
    assert client.post("/chat", headers=ah, json={"user_id": vid, "message": "hi"}).status_code == 403
    # victim task untouched
    assert client.get(f"/tasks?start={today}&end={today}", headers=vh).json()[0]["status"] == "pending"


def test_jwt_forgery_rejected(client):
    def b64(x):
        return base64.urlsafe_b64encode(json.dumps(x).encode()).rstrip(b"=").decode()
    vid, vh, _ = _register(client, "victim")
    none_tok = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': str(vid), 'exp': 9999999999})}."
    assert client.get("/users/me", headers={"Authorization": f"Bearer {none_tok}"}).status_code == 401
    h, pl = b64({"alg": "HS256", "typ": "JWT"}), b64({"sub": str(vid), "exp": 9999999999})
    sig = base64.urlsafe_b64encode(
        hmac.new(b"wrong-secret", f"{h}.{pl}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    assert client.get("/users/me", headers={"Authorization": f"Bearer {h}.{pl}.{sig}"}).status_code == 401
    assert client.get("/users/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_input_validation(client):
    _, vh, _ = _register(client, "victim")
    today = date.today().isoformat()
    # stored-XSS markup is stripped, not stored
    r = client.post("/tasks", headers=vh, json={
        "title": "<script>alert(1)</script>Run", "description": "<img src=x onerror=alert(1)>notes",
        "date": today, "start_time": "20:00", "end_time": "21:00"})
    assert r.status_code == 200 and "<script>" not in r.json()["title"]
    # end before start rejected
    assert client.post("/tasks", headers=vh, json={
        "title": "bad", "date": today, "start_time": "21:00", "end_time": "20:00"}).status_code == 422
    # oversized title / weak password rejected
    assert client.post("/tasks", headers=vh, json={
        "title": "x" * 5000, "date": today, "start_time": "20:00", "end_time": "21:00"}).status_code == 422
    assert client.post("/users", json={"name": "W", "email": "w2-sec@example.com",
                                       "password": "a"}).status_code == 422
    # actual_minutes bounded
    task = client.post("/tasks", headers=vh, json={
        "title": "T", "date": today, "start_time": "18:00", "end_time": "19:00"}).json()
    assert client.patch(f"/tasks/{task['id']}", headers=vh,
                        json={"actual_minutes": -5}).status_code == 422
    assert client.patch(f"/tasks/{task['id']}", headers=vh,
                        json={"actual_minutes": 10**9}).status_code == 422


def test_llm_action_caps(client):
    """A prompt-injected LLM must not mass-delete, mass-create, or rename the user."""
    from app.db import SessionLocal
    from app.models import User
    uid, vh, _ = _register(client, "victim")
    today = date.today().isoformat()
    for i in range(3):
        client.post("/tasks", headers=vh, json={
            "title": f"Task {i}", "date": today, "start_time": "18:00", "end_time": "19:00"})
    db = SessionLocal()
    user = db.get(User, uid)
    hostile = (
        [{"type": "delete_task", "match_title": f"Task {i}", "date": today} for i in range(3)]
        + [{"type": "update_settings", "fields": {"name": "PWNED", "theme": "hacked"}}]
        + [{"type": "create_task", "title": f"Spam {i}", "date": today,
            "start_time": "20:00", "end_time": "21:00", "category": "other"} for i in range(12)]
        + [{"type": "set_status", "match_title": "Task 0", "date": today,
            "status": "partial", "actual_minutes": 99999}]
    )
    # Executor defense-in-depth: raw move/status/delete plans without a
    # guard-resolved task_id cannot mutate anything.
    raw_idless = [a for a in hostile if a["type"] in ("move_task", "set_status", "delete_task")]
    assert act_svc.execute(db, uid, user, raw_idless) == []
    checked = guard_svc.preflight(db, uid, user, hostile)
    assert checked["requires_confirmation"]  # hostile mixed plan must wait for user
    done = act_svc.execute(db, uid, user, checked["actions"])
    db.refresh(user)
    remaining = client.get(f"/tasks?start={today}&end={today}", headers=vh).json()
    titles = [t["title"] for t in remaining]
    assert sum(1 for t in titles if t.startswith("Task")) == 2, titles  # at most 1 deleted
    assert sum(1 for t in titles if t.startswith("Spam")) <= 7           # create cap
    assert user.name != "PWNED"                                          # identity protected
    assert user.theme == "system"                                        # invalid theme rejected by allow-list
    surviving = [t for t in remaining if t["title"].startswith("Task")]
    assert all((t["actual_minutes"] or 0) <= 1440 for t in surviving)
    db.close()
