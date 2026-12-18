"""Deterministic hallucination guards for LLM-proposed chat actions.

The model may propose a plan, but it never gets to declare that the plan is
safe or already applied. This module:

* validates every proposed action without mutating the database;
* resolves title matches to the exact task(s) they would affect;
* classifies destructive or ambiguous plans as requiring confirmation;
* produces a backend-authored summary from the validated plan;
* captures inverse snapshots so confirmed turns can be undone;
* detects success language that is contradicted by executed actions.

No guard in this file calls the LLM. All decisions are reproducible from
the database state and the proposed action list.
"""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Category, Goal, Memory, NotificationPref, Status, Task
from ..schemas import _clean_text

ALLOWED_TYPES = {
    "create_task",
    "move_task",
    "set_status",
    "delete_task",
    "add_goal",
    "remember",
    "update_settings",
    "set_notification_pref",
}
SETTING_FIELDS = {"theme", "notifications_enabled", "alarm_ringtone", "notification_ringtone"}
MEMORY_KINDS = {"goal", "study", "workout", "diet", "preference", "event", "progress"}
MAX_ACTIONS = 10
MAX_CREATES = 7
PENDING_TTL = timedelta(minutes=10)
UNDO_TTL = timedelta(hours=24)

_SUCCESS_RE = re.compile(
    r"\b(?:done|completed|i(?:'ve| have)?\s+(?:added|created|scheduled|moved|updated|changed|deleted|removed|saved|marked|set|turned)|"
    r"successfully|has been (?:added|created|scheduled|moved|updated|changed|deleted|removed|saved|marked|set)|"
    r"is now|are now|i'll keep|i set|set to|saved|added|created|moved|updated|changed|deleted|removed|marked)\b",
    re.IGNORECASE,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _parse_time(value: Any) -> time | None:
    try:
        return datetime.strptime(str(value), "%H:%M").time()
    except (ValueError, TypeError):
        return None


def _clean(value: Any, limit: int) -> str:
    return _clean_text(str(value or ""))[:limit]


def _task_snapshot(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "user_id": task.user_id,
        "title": task.title,
        "description": task.description or "",
        "date": task.date.isoformat(),
        "start_time": task.start_time.strftime("%H:%M"),
        "end_time": task.end_time.strftime("%H:%M"),
        "category": task.category.value,
        "status": task.status.value,
        "actual_minutes": task.actual_minutes,
        "alarm_enabled": task.alarm_enabled,
        "alarm_minutes_before": task.alarm_minutes_before,
        "alarm_ringtone": task.alarm_ringtone or "",
        "notification_enabled": task.notification_enabled,
        "recurring": task.recurring or "none",
    }


def _resolve_matches(db: Session, user_id: int, match_title: Any, on: date | None) -> list[Task]:
    needle = _clean(match_title, 255).lower()
    if not needle:
        return []
    q = select(Task).where(Task.user_id == user_id)
    if on:
        q = q.where(Task.date == on)
    tasks = db.scalars(q.order_by(Task.date, Task.start_time, Task.id)).all()
    exact = [task for task in tasks if task.title.lower() == needle]
    if exact:
        return exact
    return [task for task in tasks if needle in task.title.lower()]


def _validate_recurring(value: Any) -> str | None:
    recurring = str(value or "none")
    if recurring in ("none", "daily", "weekly", "monthly"):
        return recurring
    if re.fullmatch(r"weekdays:(\d,?)+", recurring):
        try:
            days = [int(x) for x in recurring.split(":", 1)[1].split(",") if x.strip()]
        except ValueError:
            return None
        if days and all(0 <= day <= 6 for day in days) and len(set(days)) == len(days):
            return recurring
    return None


def preflight(db: Session, user_id: int, user, raw_actions: Any) -> dict[str, Any]:
    """Validate proposed actions read-only and classify confirmation risk.

    Returns ``actions`` (normalized, executable), ``issues``, snapshots for
    undo/confirmation, and ``requires_confirmation``. Nothing is committed.
    """
    issues: list[str] = []
    normalized: list[dict[str, Any]] = []
    inverse: list[dict[str, Any]] = []
    requires_confirmation = False
    seen_types: list[str] = []

    if raw_actions is None:
        raw_actions = []
    if not isinstance(raw_actions, list):
        return {
            "actions": [], "issues": ["The assistant returned an invalid action list."],
            "inverse": [], "requires_confirmation": False, "summaries": [],
        }
    if len(raw_actions) > MAX_ACTIONS:
        issues.append(f"Ignored actions after the first {MAX_ACTIONS} proposed actions.")
        raw_actions = raw_actions[:MAX_ACTIONS]

    creates = 0
    deletes = 0

    for raw in raw_actions:
        if not isinstance(raw, dict):
            issues.append("Ignored a malformed proposed action.")
            continue
        action_type = str(raw.get("type") or "")
        if action_type not in ALLOWED_TYPES:
            issues.append(f"Ignored unsupported action '{action_type or 'unknown'}'.")
            continue
        seen_types.append(action_type)
        a = deepcopy(raw)

        if action_type == "create_task":
            creates += 1
            if creates > MAX_CREATES:
                issues.append("Ignored extra tasks beyond the per-turn creation limit.")
                continue
            title = _clean(a.get("title"), 255)
            d = _parse_date(a.get("date"))
            start = _parse_time(a.get("start_time"))
            end = _parse_time(a.get("end_time"))
            recurring = _validate_recurring(a.get("recurring", "none"))
            if not title or not d or not start or not end or end <= start or recurring is None:
                issues.append("Ignored an incomplete or invalid new task.")
                continue
            try:
                category = Category(str(a.get("category", "other"))).value
            except ValueError:
                issues.append("Ignored a new task with an unsupported category.")
                continue
            alarm_before = a.get("alarm_minutes_before", 0)
            if not isinstance(alarm_before, (int, float)) or not 0 <= float(alarm_before) <= 1440:
                issues.append("Ignored a new task with an invalid alarm lead time.")
                continue
            action = {
                "type": action_type,
                "title": title,
                "description": _clean(a.get("description", ""), 5000),
                "date": d.isoformat(),
                "start_time": start.strftime("%H:%M"),
                "end_time": end.strftime("%H:%M"),
                "category": category,
                "recurring": recurring,
                "alarm_minutes_before": int(alarm_before),
                "alarm_enabled": bool(a.get("alarm_enabled", True)),
                "notification_enabled": bool(a.get("notification_enabled", True)),
                "alarm_ringtone": _clean(a.get("alarm_ringtone", ""), 255),
            }
            normalized.append(action)
            inverse.append({"op": "delete_tasks_by_snapshot", "match": action})
            if creates > 1 or action["recurring"] != "none":
                requires_confirmation = True

        elif action_type in ("move_task", "set_status", "delete_task"):
            match_title = _clean(a.get("match_title"), 255)
            on = _parse_date(a.get("date"))
            expected = a.get("expected") if isinstance(a.get("expected"), dict) else None
            if expected and expected.get("id"):
                pinned = db.get(Task, expected["id"])
                matches = [pinned] if pinned is not None and pinned.user_id == user_id else []
            else:
                matches = _resolve_matches(db, user_id, match_title, on)
            if not match_title or not matches:
                issues.append(f"Could not confidently find '{match_title or 'that task'}'.")
                continue
            if len(matches) > 1:
                issues.append(
                    f"'{match_title}' matches {len(matches)} tasks; refusing to guess which one."
                )
                requires_confirmation = True
                continue
            task = matches[0]
            if expected is not None:
                current = _task_snapshot(task)
                if any(current.get(k) != expected.get(k) for k in current):
                    issues.append(
                        f"'{task.title}' changed since this was proposed; "
                        "please confirm the updated change."
                    )
            action: dict[str, Any] = {
                "type": action_type,
                "match_title": match_title,
                "date": on.isoformat() if on else task.date.isoformat(),
                "task_id": task.id,
                "resolved_title": task.title,
                "expected": _task_snapshot(task),
            }
            if action_type == "move_task":
                new_date = _parse_date(a.get("date")) or task.date
                new_start = _parse_time(a.get("start_time")) or task.start_time
                new_end = _parse_time(a.get("end_time")) or task.end_time
                # If only one endpoint is supplied, preserve a valid duration by
                # shifting the other endpoint by the same delta.
                if a.get("start_time") and not a.get("end_time"):
                    delta = timedelta(
                        hours=new_start.hour - task.start_time.hour,
                        minutes=new_start.minute - task.start_time.minute,
                    )
                    shifted = (datetime.combine(task.date, task.end_time) + delta).time()
                    new_end = shifted
                if a.get("end_time") and not a.get("start_time"):
                    delta = timedelta(
                        hours=new_end.hour - task.end_time.hour,
                        minutes=new_end.minute - task.end_time.minute,
                    )
                    new_start = (datetime.combine(task.date, task.start_time) + delta).time()
                if datetime.combine(new_date, new_end) <= datetime.combine(new_date, new_start):
                    issues.append("Ignored a move that would make the end time invalid.")
                    continue
                action.update({
                    "date": new_date.isoformat(),
                    "start_time": new_start.strftime("%H:%M"),
                    "end_time": new_end.strftime("%H:%M"),
                })
                requires_confirmation = True
            elif action_type == "set_status":
                try:
                    status = Status(str(a.get("status")))
                except ValueError:
                    issues.append("Ignored a status change with an unsupported status.")
                    continue
                actual = a.get("actual_minutes")
                if actual is not None:
                    if not isinstance(actual, (int, float)) or not 0 <= float(actual) <= 1440:
                        issues.append("Ignored a status change with invalid actual minutes.")
                        continue
                    actual = float(actual)
                action.update({"status": status.value, "actual_minutes": actual})
            else:
                deletes += 1
                if deletes > 1:
                    issues.append("Ignored extra deletions beyond the per-turn limit.")
                    continue
                requires_confirmation = True
            normalized.append(action)
            inverse.append({"op": "restore_task", "task": _task_snapshot(task)})

        elif action_type == "add_goal":
            title = _clean(a.get("title"), 255)
            if not title:
                issues.append("Ignored an empty goal.")
                continue
            normalized.append({
                "type": action_type,
                "title": title,
                "description": _clean(a.get("description", ""), 5000),
            })
            inverse.append({"op": "delete_goal_by_title", "user_id": user_id, "title": title})

        elif action_type == "remember":
            kind = str(a.get("kind", "preference"))
            key = _clean(a.get("key"), 255)
            value = _clean(a.get("value"), 500)
            if kind not in MEMORY_KINDS or not key or not value:
                issues.append("Ignored an invalid memory.")
                continue
            existing = db.scalar(
                select(Memory).where(
                    Memory.user_id == user_id, Memory.kind == kind, Memory.key == key
                )
            )
            normalized.append({"type": action_type, "kind": kind, "key": key, "value": value})
            inverse.append({
                "op": "restore_memory",
                "kind": kind,
                "key": key,
                "existed": existing is not None,
                "value": existing.value if existing else None,
            })

        elif action_type == "set_notification_pref":
            category = str(a.get("category", "all")).lower()
            if category != "all" and category not in [c.value for c in Category]:
                issues.append("Ignored a notification rule with an unsupported category.")
                continue
            weekday = a.get("weekday")
            if weekday is not None:
                if not isinstance(weekday, (int, float)) or not float(weekday).is_integer() or not 0 <= int(weekday) <= 6:
                    issues.append("Ignored a notification rule with an invalid weekday.")
                    continue
                weekday = int(weekday)
            enabled = a.get("enabled", True)
            if not isinstance(enabled, bool):
                issues.append("Ignored a notification rule with an invalid enabled value.")
                continue
            existing = db.scalar(
                select(NotificationPref).where(
                    NotificationPref.user_id == user_id,
                    NotificationPref.category == category,
                    NotificationPref.weekday == weekday,
                )
            )
            normalized.append({
                "type": action_type,
                "category": category,
                "weekday": weekday,
                "enabled": enabled,
            })
            inverse.append({
                "op": "restore_notification_pref",
                "category": category,
                "weekday": weekday,
                "existed": existing is not None,
                "enabled": existing.enabled if existing else None,
            })
            requires_confirmation = True

        elif action_type == "update_settings":
            raw_fields = a.get("fields")
            if not isinstance(raw_fields, dict):
                issues.append("Ignored invalid settings changes.")
                continue
            fields: dict[str, Any] = {}
            previous: dict[str, Any] = {}
            for key, value in raw_fields.items():
                if key not in SETTING_FIELDS:
                    issues.append(f"Ignored unsupported setting '{key}'.")
                    continue
                previous[key] = getattr(user, key)
                if key == "notifications_enabled":
                    if not isinstance(value, bool):
                        issues.append("Ignored an invalid notifications setting.")
                        continue
                    fields[key] = value
                elif key == "theme":
                    value_clean = _clean(value, 255)
                    if value_clean not in ("system", "light", "dark"):
                        issues.append("Ignored an unsupported theme.")
                        continue
                    fields[key] = value_clean
                else:
                    fields[key] = _clean(value, 255)
            # No-op guard: proposing the value the user already has is not a
            # change (the model sometimes echoes the current ringtone when
            # asked for an unrelated alarm-lead preference). Skip silently.
            fields = {k: v for k, v in fields.items() if getattr(user, k) != v}
            if fields:
                normalized.append({"type": action_type, "fields": fields})
                inverse.append({"op": "restore_user_settings", "fields": previous})
                requires_confirmation = True

    # Mixed plans are harder to verify and easier to misunderstand. Ask the
    # user to confirm the exact backend-generated summary before execution.
    # Exception: the deterministic goal fallback pairs add_goal+remember;
    # both are additive and unambiguous, so they do not need a confirmation
    # round-trip.
    normalized_types = {x["type"] for x in normalized}
    if len(normalized_types) > 1 and normalized_types != {"add_goal", "remember"}:
        requires_confirmation = True
    if len(normalized) > 1 and any(
        x["type"] in ("move_task", "set_status", "delete_task", "update_settings", "set_notification_pref")
        for x in normalized
    ):
        requires_confirmation = True

    return {
        "actions": normalized,
        "issues": issues,
        "inverse": inverse,
        "requires_confirmation": bool(requires_confirmation and normalized),
        "summaries": [describe_proposed(a) for a in normalized],
    }


def describe_proposed(action: dict[str, Any]) -> str:
    """Backend-authored description; never trust model prose for effects."""
    t = action.get("type")
    if t == "create_task":
        bits = [f"Add '{action['title']}'", action["date"], f"{action['start_time']}–{action['end_time']}"]
        if action.get("recurring") not in (None, "none"):
            bits.append(f"recurring: {action['recurring']}")
        return " · ".join(bits)
    if t == "move_task":
        return (f"Move '{action.get('resolved_title', action.get('match_title', 'task'))}' to "
                f"{action['date']} {action['start_time']}–{action['end_time']}")
    if t == "set_status":
        return (f"Mark '{action.get('resolved_title', action.get('match_title', 'task'))}' "
                f"as {action['status']}" + (f" ({action['actual_minutes']} minutes)"
                if action.get("actual_minutes") is not None else ""))
    if t == "delete_task":
        return f"Delete '{action.get('resolved_title', action.get('match_title', 'task'))}'"
    if t == "add_goal":
        return f"Add goal '{action['title']}'"
    if t == "remember":
        return f"Remember {action['kind']}:{action['key']} = {action['value']}"
    if t == "set_notification_pref":
        day = "every day" if action.get("weekday") is None else [
            "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
        ][action["weekday"]]
        return f"Set {action['category']} notifications {'on' if action['enabled'] else 'off'} ({day})"
    if t == "update_settings":
        return "Change settings: " + ", ".join(
            f"{k}={v}" for k, v in action.get("fields", {}).items()
        )
    return "Apply change"


def describe_executed(action: dict[str, Any]) -> str:
    if action.get("type") == "task_created":
        task = action.get("task") or {}
        return f"Added '{action.get('title')}'" + (
            f" on {task['date']} {task['start_time']}–{task['end_time']}" if task else ""
        )
    task = action.get("task") or {}
    title = action.get("title") or task.get("title") or "task"
    when = (f" {task['date']} {task['start_time']}–{task['end_time']}"
            if task.get("date") else "")
    if action.get("type") == "task_moved":
        return f"Moved '{title}'{when}"
    if action.get("type") == "task_deleted":
        return f"Deleted '{title}'"
    if action.get("type") == "task_status_updated":
        return f"Updated '{title}' to {action.get('status', '')}".strip()
    if action.get("type") == "status_set":
        return f"Marked '{title}' as {action.get('status', '')}".strip()
    if action.get("type") == "goal_added":
        return f"Added goal '{action.get('title', 'goal')}'"
    if action.get("type") == "remembered":
        return f"Remembered {action.get('kind', '')}:{action.get('key', '')}"
    if action.get("type") == "settings_updated":
        return "Updated settings: " + ", ".join(
            f"{k}={v}" for k, v in (action.get("fields") or {}).items()) or "Updated settings"
    if action.get("type") == "notification_pref_set":
        day = "every day" if action.get("weekday") is None else [
            "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
        ][action["weekday"]]
        return (f"Set {action.get('category', '')} notifications "
                f"{'on' if action.get('enabled') else 'off'} ({day})")
    return describe_proposed(action)


def claims_success(reply: str) -> bool:
    return bool(_SUCCESS_RE.search(reply or ""))


def has_unbacked_success_claim(reply: str, executed: list[dict[str, Any]]) -> bool:
    """True when the reply claims a change but no action actually ran."""
    return not executed and claims_success(reply)


PENDING_EXPIRES = PENDING_TTL
UNDO_EXPIRES = UNDO_TTL
