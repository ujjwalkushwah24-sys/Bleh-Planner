"""Plans hierarchy, alert inheritance, contextual chat, dashboard history.

The LLM is disabled so chat runs the deterministic rule path - contextual
answers must still be grounded in stored plan contents only.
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

from app.db import Base, engine
from app.main import app


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    # Ponytail: full-suite runs share one process; reset the in-memory rate
    # limiter so the 120/min window does not bleed 429s across test modules.
    from app.main import _request_log
    _request_log.clear()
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
    return body["user"]["id"], {"Authorization": f"Bearer {body['access_token']}"}


def make_plan(client, headers, title, parent_id=None, **kw):
    body = {"title": title, "parent_id": parent_id, **kw}
    r = client.post("/plans", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def make_task(client, headers, title, plan_id=None, days=0, **kw):
    d = (date.today() + timedelta(days=days)).isoformat()
    body = {
        "title": title, "date": d, "start_time": "07:00", "end_time": "08:00",
        "category": "workout", "plan_id": plan_id, **kw,
    }
    r = client.post("/tasks", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_manual_plan_tree_deep_nesting_and_notes(client):
    uid, headers = auth(client)
    root = make_plan(client, headers, "Leg Workout", category="workout")
    strength = make_plan(client, headers, "Strength", parent_id=root["id"])
    upper = make_plan(client, headers, "Upper Body", parent_id=strength["id"])
    deep = upper
    for i in range(9):  # 12 levels deep total - no fixed depth limit
        deep = make_plan(client, headers, f"Level {i}", parent_id=deep["id"])
    task = make_task(client, headers, "Squats", plan_id=deep["id"])

    fetched = client.get(f"/plans/{deep['id']}", headers=headers).json()
    assert [b["title"] for b in fetched["breadcrumbs"]][:2] == ["Leg Workout", "Strength"]
    assert len(fetched["breadcrumbs"]) == 11
    assert fetched["task_count"] == 1

    note = client.post("/plans/notes", headers=headers,
                       json={"plan_id": root["id"], "title": "Warm-up", "content": "5 min bike"})
    assert note.status_code == 200, note.text
    notes = client.get(f"/plans/notes?plan_id={root['id']}", headers=headers).json()
    assert len(notes) == 1 and notes[0]["content"] == "5 min bike"

    roots = client.get("/plans", headers=headers).json()
    assert [p["title"] for p in roots] == ["Leg Workout"]


def test_move_rejects_cycles_and_cross_user(client):
    uid, headers = auth(client)
    _, other_headers = auth(client, "other")
    a = make_plan(client, headers, "A")
    b = make_plan(client, headers, "B", parent_id=a["id"])
    c = make_plan(client, headers, "C", parent_id=b["id"])

    # Moving A under its own descendant C would create a cycle.
    r = client.patch(f"/plans/{a['id']}", headers=headers, json={"parent_id": c["id"]})
    assert r.status_code == 422, r.text
    # Self-parent rejected.
    r = client.patch(f"/plans/{a['id']}", headers=headers, json={"parent_id": a["id"]})
    assert r.status_code == 422
    # Legitimate move: C to root level under A.
    r = client.patch(f"/plans/{c['id']}", headers=headers, json={"parent_id": a["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] == a["id"]
    # Cross-user: invisible parent, invisible plan.
    r = client.post("/plans", headers=other_headers,
                    json={"title": "Mine", "parent_id": a["id"]})
    assert r.status_code == 422
    assert client.get(f"/plans/{a['id']}", headers=other_headers).status_code == 404
    assert client.patch(f"/plans/{a['id']}", headers=other_headers,
                        json={"title": "hacked"}).status_code == 404
    assert client.delete(
        f"/plans/{a['id']}", headers=other_headers).status_code == 404
    # Parent must exist for create too.
    r = client.post("/plans", headers=headers,
                    json={"title": "Orphan", "parent_id": 999999})
    assert r.status_code == 422


def test_delete_cascades_subtree_tasks_and_notes(client):
    uid, headers = auth(client)
    root = make_plan(client, headers, "Root")
    child = make_plan(client, headers, "Child", parent_id=root["id"])
    task = make_task(client, headers, "Row", plan_id=child["id"])
    note = client.post("/plans/notes", headers=headers,
                       json={"plan_id": child["id"], "title": "n", "content": "c"}).json()
    today = date.today().isoformat()

    r = client.delete(f"/plans/{root['id']}", headers=headers)
    assert r.status_code == 200 and r.json()["subtree_plans"] == 2
    assert client.get(f"/plans/{child['id']}", headers=headers).status_code == 404
    tasks = client.get(f"/tasks?start={today}&end={today}", headers=headers).json()
    assert tasks == []
    assert client.get("/plans/notes", headers=headers).json() == []


def test_progress_rollup(client):
    uid, headers = auth(client)
    root = make_plan(client, headers, "Root")
    child = make_plan(client, headers, "Child", parent_id=root["id"])
    t1 = make_task(client, headers, "One", plan_id=child["id"])
    make_task(client, headers, "Two", plan_id=root["id"])
    client.patch(f"/tasks/{t1['id']}", headers=headers, json={"status": "completed"})

    root_after = client.get(f"/plans/{root['id']}", headers=headers).json()
    assert root_after["total_count"] == 2 and root_after["completed_count"] == 1
    assert root_after["progress_percent"] == 50.0


def test_alert_inheritance_override_and_reset(client):
    uid, headers = auth(client)
    parent = make_plan(client, headers, "Parent", alarm_enabled=False,
                       alarm_minutes_before=30, alarm_ringtone="content://tones/parent",
                       notification_enabled=False)
    child_plan = make_plan(client, headers, "Child", parent_id=parent["id"])

    # Child inherits everything (no overrides of its own).
    assert child_plan["alert_customized"] is False
    assert child_plan["effective_alarm_enabled"] is False
    assert child_plan["effective_alarm_minutes_before"] == 30
    assert child_plan["effective_alarm_ringtone"] == "content://tones/parent"
    assert child_plan["effective_notification_enabled"] is False

    # Task inside child plan inherits through the chain.
    task = make_task(client, headers, "Inherited", plan_id=child_plan["id"])
    assert task["effective_alarm_enabled"] is False
    assert task["effective_alarm_minutes_before"] == 30

    # Task-level override wins and does not affect siblings/parent.
    other = make_task(client, headers, "Overridden", plan_id=child_plan["id"],
                      alarm_enabled=True, alarm_ringtone="content://tones/mine")
    assert other["effective_alarm_enabled"] is True
    assert other["effective_alarm_ringtone"] == "content://tones/mine"
    parent_after = client.get(f"/plans/{parent['id']}", headers=headers).json()
    assert parent_after["effective_alarm_enabled"] is False

    # Reset: explicit null restores inheritance.
    r = client.patch(f"/tasks/{other['id']}", headers=headers,
                     json={"alarm_enabled": None, "alarm_ringtone": None})
    assert r.status_code == 200, r.text
    assert r.json()["alarm_enabled"] is None
    assert r.json()["effective_alarm_enabled"] is False
    assert r.json()["effective_alarm_ringtone"] == "content://tones/parent"

    # Changing parent default does not destroy an explicit child override.
    client.patch(f"/plans/{child_plan['id']}", headers=headers,
                 json={"alarm_minutes_before": 5})
    client.patch(f"/plans/{parent['id']}", headers=headers,
                 json={"alarm_minutes_before": 60})
    child_after = client.get(f"/plans/{child_plan['id']}", headers=headers).json()
    assert child_after["effective_alarm_minutes_before"] == 5
    # ...and the inheriting task (inside child plan) follows the child's
    # explicit 5 - the nearest ancestor wins over the parent's new 60.
    task_after = client.get(
        f"/tasks?start={date.today().isoformat()}&end={date.today().isoformat()}&plan_id={child_plan['id']}",
        headers=headers).json()
    plain = next(t for t in task_after if t["title"] == "Inherited")
    assert plain["effective_alarm_minutes_before"] == 5
    # A task directly in the parent follows the parent's new default.
    parent_task = make_task(client, headers, "ParentDirect", plan_id=parent["id"])
    assert parent_task["effective_alarm_minutes_before"] == 60


def test_task_plan_linkage_validation(client):
    uid, headers = auth(client)
    _, other_headers = auth(client, "other2")
    foreign = make_plan(client, other_headers, "Foreign")
    own = make_plan(client, headers, "Own")

    r = client.post("/tasks", headers=headers, json={
        "title": "X", "date": date.today().isoformat(), "start_time": "07:00",
        "end_time": "08:00", "plan_id": foreign["id"]})
    assert r.status_code == 422, r.text

    task = make_task(client, headers, "Linked", plan_id=own["id"])
    assert task["plan_id"] == own["id"]
    # Detach via explicit null.
    r = client.patch(f"/tasks/{task['id']}", headers=headers, json={"plan_id": None})
    assert r.json()["plan_id"] is None


def test_contextual_chat_grounded_and_isolated(client):
    uid, headers = auth(client)
    _, other_headers = auth(client, "other3")
    plan = make_plan(client, headers, "Leg Workout")
    make_task(client, headers, "Squats", plan_id=plan["id"])
    make_task(client, headers, "Lunges", plan_id=plan["id"], start_time="08:00", end_time="09:00")
    make_task(client, headers, "Calf Raises", plan_id=plan["id"], start_time="09:00", end_time="10:00")

    # "Explain the exercises in this plan" lists only stored items.
    r = client.post("/chat", headers=headers,
                    json={"plan_id": plan["id"], "message": "Explain the exercises in this plan"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Squats" in body["reply"] and "Lunges" in body["reply"] and "Calf Raises" in body["reply"]
    assert body["actions"] == []

    # Ordinal resolution: second item = Lunges, completion goes through guards.
    r = client.post("/chat", headers=headers,
                    json={"plan_id": plan["id"], "message": "Mark the second exercise complete"})
    assert r.status_code == 200, r.text
    tasks = client.get(f"/tasks?start={date.today().isoformat()}&end={date.today().isoformat()}&plan_id={plan['id']}",
                       headers=headers).json()
    by_title = {t["title"]: t["status"] for t in tasks}
    assert by_title["Lunges"] == "completed"
    assert by_title["Squats"] == "pending"

    # History is recoverable and plan-scoped.
    hist = client.get(f"/chat/plan/{plan['id']}", headers=headers).json()
    assert any("Explain" in m["content"] for m in hist["messages"])
    assert all(m["role"] in ("user", "assistant") for m in hist["messages"])

    # Cross-user plan context does not leak.
    r = client.post("/chat", headers=other_headers,
                    json={"plan_id": plan["id"], "message": "Explain the exercises in this plan"})
    assert r.status_code == 200
    assert r.json()["status"] == "not_found"
    assert client.get(f"/chat/plan/{plan['id']}", headers=other_headers).status_code == 404


def test_dashboard_anchor_history(client):
    uid, headers = auth(client)
    old = date.today() - timedelta(days=10)
    client.post("/tasks", headers=headers, json={
        "title": "Old session", "date": old.isoformat(), "start_time": "07:00",
        "end_time": "08:00", "category": "study"})
    client.post("/tasks", headers=headers, json={
        "title": "Today session", "date": date.today().isoformat(), "start_time": "07:00",
        "end_time": "08:00", "category": "study"})

    now = client.get(f"/dashboard/{uid}", headers=headers).json()
    assert now["anchor"] == date.today().isoformat()
    assert now["monthly"][-1]["date"] == date.today().isoformat()

    past = client.get(f"/dashboard/{uid}?end={old.isoformat()}", headers=headers).json()
    assert past["anchor"] == old.isoformat()
    assert past["monthly"][-1]["date"] == old.isoformat()
    assert past["daily"][0]["planned"] == 1
    assert len(past["weekly"]) == 7 and len(past["monthly"]) == 30


def test_list_plans_scope_all_flattens_tree(client):
    """Alarm resync needs every plan at any depth; the Planner UI default
    must stay roots-only so cards don't duplicate."""
    uid, headers = auth(client)
    root = client.post("/plans", headers=headers, json={"title": "Root"}).json()
    child = client.post("/plans", headers=headers,
                        json={"title": "Child", "parent_id": root["id"]}).json()
    client.post("/plans", headers=headers,
                json={"title": "Leaf", "parent_id": child["id"]})

    roots = client.get("/plans", headers=headers).json()
    assert [p["id"] for p in roots] == [root["id"]]

    all_plans = client.get("/plans?scope=all", headers=headers).json()
    by_title = {p["title"]: p for p in all_plans}
    assert set(by_title) == {"Root", "Child", "Leaf"}
    assert by_title["Root"]["parent_id"] is None
    assert by_title["Child"]["parent_id"] == root["id"]
    assert by_title["Leaf"]["parent_id"] == child["id"]


def test_clear_plan_schedule_with_explicit_null(client):
    """Explicit null on nullable fields clears them (removing a plan's
    schedule); required fields must survive a null untouched."""
    uid, headers = auth(client)
    plan = make_plan(client, headers, "Sched", scheduled_date="2026-12-20",
                     start_time="09:00:00", description="notes")
    cleared = client.patch(f"/plans/{plan['id']}", headers=headers, json={
        "scheduled_date": None, "start_time": None, "description": None}).json()
    assert cleared["scheduled_date"] is None
    assert cleared["start_time"] is None
    assert cleared["description"] == "notes"  # NOT NULL col: null ignored
    nulled = client.patch(f"/plans/{plan['id']}", headers=headers,
                          json={"title": None}).json()
    assert nulled["title"] == "Sched"
