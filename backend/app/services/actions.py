"""Execute only backend-normalized actions produced by ``guards.preflight``.

The LLM (or rule fallback) proposes intent; it does not execute anything.
``guards.preflight`` validates and resolves that intent without mutation.
This executor then applies the normalized actions, verifies ownership again,
and returns receipts describing what actually changed.
"""
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Category, Goal, NotificationPref, Status, Task
from . import guards, memory, planner

MAX_ACTIONS_PER_TURN = guards.MAX_ACTIONS
MAX_DESTRUCTIVE_PER_TURN = 1
MAX_CREATE_PER_TURN = guards.MAX_CREATES
MAX_ACTUAL_MINUTES = 1440.0


def _parse_date(s) -> date | None:
    try:
        return date.fromisoformat(str(s)) if s else None
    except ValueError:
        return None


def _parse_time(s) -> time | None:
    try:
        return datetime.strptime(str(s), "%H:%M").time()
    except (ValueError, TypeError):
        return None


def execute(db: Session, user_id: int, user, actions: list[dict]) -> list[dict]:
    """Execute preflight-normalized actions and return verified receipts."""
    done: list[dict] = []
    destructive = created = 0

    for a in (actions or [])[:MAX_ACTIONS_PER_TURN]:
        if not isinstance(a, dict):
            continue
        t = a.get("type")
        try:
            if t == "create_task":
                if created >= MAX_CREATE_PER_TURN:
                    continue
                d = _parse_date(a["date"])
                start = _parse_time(a["start_time"])
                end = _parse_time(a["end_time"])
                if not (a.get("title") and d and start and end and end > start):
                    continue
                try:
                    cat = Category(a.get("category", "other"))
                except ValueError:
                    continue
                created += 1
                task = planner.create_task(
                    db, user_id,
                    title=str(a["title"])[:255],
                    description=str(a.get("description", ""))[:5000],
                    date=d,
                    start_time=start,
                    end_time=end,
                    category=cat,
                    recurring=str(a.get("recurring", "none")),
                    alarm_minutes_before=int(a.get("alarm_minutes_before", 0)),
                    alarm_enabled=bool(a.get("alarm_enabled", True)),
                    notification_enabled=bool(a.get("notification_enabled", True)),
                    alarm_ringtone=str(a.get("alarm_ringtone", ""))[:255],
                )
                done.append({
                    "type": "task_created",
                    "id": task.id,
                    "title": task.title,
                    "task": {
                        "date": task.date.isoformat(),
                        "start_time": task.start_time.strftime("%H:%M"),
                        "end_time": task.end_time.strftime("%H:%M"),
                        "category": task.category.value,
                        "recurring": task.recurring,
                    },
                })

            elif t == "move_task":
                task_id = int(a.get("task_id") or 0)
                task = db.get(Task, task_id) if task_id else None
                if task is None or task.user_id != user_id:
                    continue
                new_date = _parse_date(a.get("date")) or task.date
                new_start = _parse_time(a.get("start_time")) or task.start_time
                new_end = _parse_time(a.get("end_time")) or task.end_time
                if new_end <= new_start:
                    continue
                task.date, task.start_time, task.end_time = new_date, new_start, new_end
                db.commit()
                done.append({
                    "type": "task_moved", "id": task.id, "title": task.title,
                    "task": {
                        "date": task.date.isoformat(),
                        "start_time": task.start_time.strftime("%H:%M"),
                        "end_time": task.end_time.strftime("%H:%M"),
                    },
                })

            elif t == "set_status":
                task_id = int(a.get("task_id") or 0)
                task = db.get(Task, task_id) if task_id else None
                if task is None or task.user_id != user_id:
                    continue
                task.status = Status(str(a["status"]))
                if a.get("actual_minutes") is not None:
                    task.actual_minutes = max(
                        0.0, min(float(a["actual_minutes"]), MAX_ACTUAL_MINUTES)
                    )
                db.commit()
                done.append({
                    "type": "status_set", "id": task.id, "title": task.title,
                    "status": task.status.value,
                    "actual_minutes": task.actual_minutes,
                })

            elif t == "delete_task":
                if destructive >= MAX_DESTRUCTIVE_PER_TURN:
                    continue
                destructive += 1
                task_id = int(a.get("task_id") or 0)
                task = db.get(Task, task_id) if task_id else None
                if task is None or task.user_id != user_id:
                    continue
                title = task.title
                db.delete(task)
                db.commit()
                done.append({"type": "task_deleted", "id": task_id, "title": title})

            elif t == "add_goal":
                title = str(a.get("title") or "").strip()
                if not title:
                    continue
                goal = Goal(
                    user_id=user_id,
                    title=title[:255],
                    description=str(a.get("description", ""))[:5000],
                )
                db.add(goal)
                db.commit()
                db.refresh(goal)
                done.append({"type": "goal_added", "id": goal.id, "title": goal.title})

            elif t == "remember":
                kind = str(a.get("kind", "preference"))
                key = str(a.get("key") or "")
                value = str(a.get("value") or "")
                if kind not in guards.MEMORY_KINDS or not key or not value:
                    continue
                memory.remember(db, user_id, kind, key[:255], value[:500])
                done.append({"type": "remembered", "kind": kind, "key": key[:255]})

            elif t == "set_notification_pref":
                cat = str(a.get("category", "all")).lower()
                if cat != "all" and cat not in [c.value for c in Category]:
                    continue
                weekday = a.get("weekday")
                weekday = int(weekday) if weekday is None or (
                    isinstance(weekday, (int, float)) and float(weekday).is_integer()
                    and 0 <= int(weekday) <= 6
                ) else -999
                if weekday == -999:
                    continue
                enabled = bool(a.get("enabled", True))
                pref = db.scalar(select(NotificationPref).where(
                    NotificationPref.user_id == user_id,
                    NotificationPref.category == cat,
                    NotificationPref.weekday == weekday,
                ))
                if pref is None:
                    db.add(NotificationPref(
                        user_id=user_id, category=cat, weekday=weekday, enabled=enabled
                    ))
                else:
                    pref.enabled = enabled
                db.commit()
                done.append({
                    "type": "notification_pref_set",
                    "category": cat, "weekday": weekday, "enabled": enabled,
                })

            elif t == "update_settings":
                raw_fields = a.get("fields") or {}
                fields = {}
                for key, value in raw_fields.items():
                    if key not in guards.SETTING_FIELDS:
                        continue
                    if key == "notifications_enabled" and not isinstance(value, bool):
                        continue
                    if key == "theme" and value not in ("system", "light", "dark"):
                        continue
                    fields[key] = value
                if not fields:
                    continue
                for key, value in fields.items():
                    setattr(user, key, value)
                db.commit()
                done.append({"type": "settings_updated", "fields": fields})

        except Exception:
            db.rollback()
            continue
    return done


def undo_inverse(db: Session, user_id: int, user, inverse: list[dict]) -> list[dict]:
    """Apply backend-captured inverse snapshots in reverse order.

    Every record is re-checked against ``user_id`` immediately before use.
    Unknown/malformed inverse entries are skipped rather than trusted.
    """
    undone: list[dict] = []
    for item in reversed(inverse or []):
        if not isinstance(item, dict):
            continue
        op = item.get("op")
        try:
            if op == "delete_tasks_by_snapshot":
                match = item.get("match") or {}
                title = str(match.get("title") or "")
                d = _parse_date(match.get("date"))
                start = _parse_time(match.get("start_time"))
                base_id = int(item.get("base_task_id") or 0)
                if title and d and start:
                    tasks = db.scalars(select(Task).where(
                        Task.user_id == user_id,
                        Task.title == title,
                        Task.date == d,
                        Task.start_time == start,
                    )).all()
                else:
                    tasks = []
                # Recurrence expansion creates real rows. Undo those too,
                # identified by identical title/time/category/description and
                # dates generated from the confirmed recurring rule. The base
                # task ID is preserved when available so a pre-existing copy is
                # not conflated with the newly-created one.
                recurring = str(match.get("recurring", "none"))
                if d and recurring != "none":
                    expanded_dates = planner.expand_recurrence(d, recurring)
                    created_ids = {int(x) for x in item.get("created_task_ids", []) if isinstance(x, int)}
                    expanded = db.scalars(select(Task).where(
                        Task.user_id == user_id,
                        Task.title == title,
                        Task.start_time == start,
                        Task.date.in_(expanded_dates),
                    )).all()
                    for candidate in expanded:
                        if created_ids and candidate.id not in created_ids:
                            # A matching row may be a legitimate older task;
                            # only remove rows we know this action created.
                            continue
                        if candidate not in tasks:
                            tasks.append(candidate)
                if base_id:
                    base = db.get(Task, base_id)
                    if base is not None and base.user_id == user_id and base not in tasks:
                        tasks.append(base)
                for task in tasks:
                    db.delete(task)
                if tasks:
                    db.commit()
                    undone.append({"type": "task_deleted", "title": title})

            elif op == "restore_task":
                snap = item.get("task") or {}
                task_id = int(snap.get("id") or 0)
                existing = db.get(Task, task_id) if task_id else None
                values = {
                    "title": str(snap["title"])[:255],
                    "description": str(snap.get("description", "")),
                    "date": _parse_date(snap["date"]),
                    "start_time": _parse_time(snap["start_time"]),
                    "end_time": _parse_time(snap["end_time"]),
                    "category": Category(str(snap.get("category", "other"))),
                    "status": Status(str(snap.get("status", "pending"))),
                    "actual_minutes": float(snap.get("actual_minutes") or 0),
                    # NULL = inherit (pre-upgrade snapshots may lack keys) -
                    # bool(None)/int(None) would corrupt or crash restore.
                    "alarm_enabled": (None if snap.get("alarm_enabled") is None
                                      else bool(snap["alarm_enabled"])),
                    "alarm_minutes_before": (None if snap.get("alarm_minutes_before") is None
                                             else int(snap["alarm_minutes_before"])),
                    "alarm_ringtone": str(snap.get("alarm_ringtone") or "")[:255] or None,
                    "notification_enabled": (None if snap.get("notification_enabled") is None
                                             else bool(snap["notification_enabled"])),
                    "recurring": str(snap.get("recurring", "none")),
                }
                if not all([values["title"], values["date"], values["start_time"], values["end_time"]]):
                    continue
                if existing is not None:
                    if existing.user_id != user_id:
                        continue
                    for key, value in values.items():
                        setattr(existing, key, value)
                    task = existing
                else:
                    task = Task(user_id=user_id, **values)
                    db.add(task)
                db.commit()
                db.refresh(task)
                undone.append({"type": "task_restored", "id": task.id, "title": task.title})

            elif op == "delete_goal_by_title":
                if int(item.get("user_id") or 0) != user_id:
                    continue
                title = str(item.get("title") or "")
                goals = db.scalars(select(Goal).where(
                    Goal.user_id == user_id, Goal.title == title
                )).all()
                for goal in goals:
                    db.delete(goal)
                if goals:
                    db.commit()
                    undone.append({"type": "goal_deleted", "title": title})

            elif op == "restore_memory":
                kind = str(item.get("kind") or "")
                key = str(item.get("key") or "")
                if kind not in guards.MEMORY_KINDS or not key:
                    continue
                from ..models import Memory
                mem = db.scalar(select(Memory).where(
                    Memory.user_id == user_id, Memory.kind == kind, Memory.key == key
                ))
                if item.get("existed"):
                    if mem is None:
                        mem = Memory(user_id=user_id, kind=kind, key=key,
                                     value=str(item.get("value") or "")[:1000])
                        db.add(mem)
                    else:
                        mem.value = str(item.get("value") or "")[:1000]
                elif mem is not None:
                    db.delete(mem)
                db.commit()
                undone.append({"type": "memory_restored", "kind": kind, "key": key})

            elif op == "restore_notification_pref":
                category = str(item.get("category") or "all")
                weekday = item.get("weekday")
                weekday = int(weekday) if weekday is None or (
                    isinstance(weekday, (int, float)) and float(weekday).is_integer()
                    and 0 <= int(weekday) <= 6
                ) else -999
                if weekday == -999:
                    continue
                pref = db.scalar(select(NotificationPref).where(
                    NotificationPref.user_id == user_id,
                    NotificationPref.category == category,
                    NotificationPref.weekday == weekday,
                ))
                if item.get("existed"):
                    if pref is None:
                        db.add(NotificationPref(
                            user_id=user_id, category=category,
                            weekday=weekday, enabled=bool(item.get("enabled")),
                        ))
                    else:
                        pref.enabled = bool(item.get("enabled"))
                elif pref is not None:
                    db.delete(pref)
                db.commit()
                undone.append({
                    "type": "notification_pref_restored",
                    "category": category, "weekday": weekday,
                })

            elif op == "restore_user_settings":
                fields = {
                    k: v for k, v in (item.get("fields") or {}).items()
                    if k in guards.SETTING_FIELDS
                }
                if "theme" in fields and fields["theme"] not in ("system", "light", "dark"):
                    fields.pop("theme")
                if "notifications_enabled" in fields and not isinstance(
                    fields["notifications_enabled"], bool
                ):
                    fields.pop("notifications_enabled")
                for key, value in fields.items():
                    setattr(user, key, value)
                if fields:
                    db.commit()
                    undone.append({"type": "settings_restored", "fields": list(fields)})
        except Exception:
            db.rollback()
            continue
    return undone
