"""Chat engine: context -> proposal -> guards -> confirmation/execution -> receipt.

The LLM may propose natural-language intent, but it never writes to the
database. ``guards.preflight`` validates and resolves the proposal first.
Low-risk unambiguous plans may execute immediately; risky, destructive,
settings-changing, or ambiguous plans must be confirmed by the user using
the exact backend-generated summary. Executed turns create an undo record.
"""
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Message, PendingAction, UndoRecord, User
from . import actions as act, guards, llm, memory
from .student import validate_student_for_user
from .traces import record_verified_trace

log = logging.getLogger(__name__)


def _capture_trace(db: Session, user: User, payload: dict[str, Any]) -> None:
    try:
        record_verified_trace(db, user.id, payload)
    except Exception:
        # Training capture is optional telemetry; it must never change planner behavior.
        log.warning("training trace capture failed", exc_info=True)


def _trace_payload(
    source_message: str,
    proposal: dict[str, Any] | None,
    validated_actions: list[dict[str, Any]],
    confirmation_status: str,
    receipt: list[dict[str, Any]],
    lifecycle_status: str,
    correction_status: str = "none",
) -> dict[str, Any]:
    proposal = proposal if isinstance(proposal, dict) else {}
    return {
        "request_text": source_message,
        "context": {},
        "teacher_proposal": proposal,
        "validated_actions": validated_actions,
        "confirmation_status": confirmation_status,
        "execution_receipt": receipt,
        "correction_status": correction_status,
        "provider": proposal.get("provider", "fallback"),
        "model": proposal.get("model", "fallback"),
        "latency_ms": proposal.get("latency_ms"),
        "outcome": proposal.get("outcome", lifecycle_status),
        "lifecycle_status": lifecycle_status,
    }


def _naive_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo else value


def _is_expired(value: datetime) -> bool:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return _naive_utc(value) <= now


def _save_exchange(db: Session, user_id: int, user_text: str, assistant_text: str,
                   plan_id: int | None = None) -> None:
    db.add(Message(user_id=user_id, plan_id=plan_id, role="user", content=user_text))
    db.add(Message(user_id=user_id, plan_id=plan_id, role="assistant", content=assistant_text))
    db.commit()


def _uniq(items: list[str]) -> list[str]:
    """De-duplicate preserving order (preflight can emit one issue per op)."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _ground_reply(reply: str, executed: list[dict], issues: list[str]) -> str:
    """Replace unsupported success claims with backend-verified receipts."""
    issues = _uniq(issues)
    if executed:
        done_bits = " · ".join(guards.describe_executed(e) for e in executed)
        grounded = f"{reply}\n\n✓ {done_bits}"
    elif guards.claims_success(reply):
        grounded = (
            "I haven't changed anything yet.\n\n"
            "⚠ Nothing was saved — please confirm or rephrase."
        )
    else:
        grounded = reply
    if issues:
        grounded += "\n\n⚠ " + " ".join(issues)
    return grounded


def _attach_created_task_ids(
    db: Session, user_id: int, inverse: list[dict], executed: list[dict]
) -> None:
    """Bind create-undo snapshots to the exact task rows just created.

    ``planner.create_task`` returns only the base task, while recurrence
    expansion inserts sibling rows. Attach their IDs from the database so
    undo removes this turn's expanded rows without deleting older identical
    tasks. The lookup is title/date/time scoped and ownership-checked.
    """
    from ..models import Task
    from . import planner

    created = [e for e in executed if e.get("type") == "task_created"]
    if not created:
        return
    for item in inverse:
        if item.get("op") != "delete_tasks_by_snapshot":
            continue
        match = item.get("match") or {}
        for receipt in created:
            task_info = receipt.get("task") or {}
            if (
                receipt.get("title") == match.get("title")
                and task_info.get("date") == match.get("date")
                and task_info.get("start_time") == match.get("start_time")
            ):
                base_id = int(receipt.get("id") or 0)
                item["base_task_id"] = base_id
                ids = {base_id} if base_id else set()
                try:
                    base_date = date.fromisoformat(str(match.get("date")))
                except Exception:
                    base_date = None
                recurring = str(match.get("recurring", "none"))
                if base_date and recurring != "none":
                    dates = planner.expand_recurrence(base_date, recurring)
                    rows = db.scalars(select(Task).where(
                        Task.user_id == user_id,
                        Task.title == str(match.get("title") or ""),
                        Task.start_time == time.fromisoformat(str(match.get("start_time"))),
                        Task.date.in_(dates),
                    )).all() if match.get("start_time") else []
                    # Only rows created after the base row are expanded siblings.
                    for row in rows:
                        if base_id and row.id > base_id:
                            ids.add(row.id)
                item["created_task_ids"] = sorted(ids)
                break


def _create_pending(
    db: Session, user_id: int, source_message: str,
    checked: dict[str, Any],
) -> PendingAction:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    pending = PendingAction(
        user_id=user_id,
        source_message=source_message,
        summary="\n".join(checked["summaries"]),
        actions=checked["actions"],
        expires_at=now + guards.PENDING_TTL,
    )
    db.add(pending)
    db.commit()
    db.refresh(pending)
    return pending


def _create_undo(
    db: Session, user_id: int, label: str, inverse: list[dict],
    executed: list[dict],
) -> UndoRecord | None:
    if not inverse or not executed:
        return None
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    record = UndoRecord(
        user_id=user_id,
        label=label,
        inverse=inverse,
        expires_at=now + guards.UNDO_TTL,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _confirm_reply(checked: dict[str, Any]) -> str:
    summary = "\n".join(f"• {s}" for s in checked["summaries"])
    issues = ""
    if checked["issues"]:
        issues = "\n\n⚠ " + " ".join(checked["issues"])
    return (
        "Please confirm this exact change before I apply it:\n"
        f"{summary}\n\n"
        "Nothing has been changed yet. Tap Confirm, or tap Cancel."
        f"{issues}"
    )


async def handle_message(db: Session, user: User, text: str, plan_id: int | None = None) -> dict:
    from . import plans as plan_svc
    plan_obj = plan_svc.owned_plan(db, plan_id, user.id) if plan_id is not None else None
    if plan_id is not None and plan_obj is None:
        # Another user's plan looks exactly like a missing one (no leak).
        return {
            "status": "not_found",
            "reply": "I couldn't find that plan. Nothing was changed.",
            "actions": [], "pending_id": None, "pending_summary": [],
            "undo_id": None, "warnings": ["plan not found"],
        }
    context = memory.build_context(db, user.id, user, plan_id=plan_id)
    if plan_obj is not None:
        # Ordered task titles for deterministic ordinal resolution offline.
        context["plan_tasks"] = [
            {"title": t.title, "date": t.date.isoformat()}
            for t in plan_svc.subtree_tasks(db, plan_obj)
        ]
    plan = await llm.plan_actions(text, context)
    if plan is None:
        plan = rule_fallback(text, context)

    shadow_report = None
    if isinstance(plan, dict) and isinstance(plan.get("student_shadow"), dict):
        shadow_report = validate_student_for_user(db, user, plan["student_shadow"])
        shadow_report = {
            "mode": "shadow",
            **shadow_report,
            "proposal_rejected": shadow_report["rejected"],
            "executed": False,
        }
    proposed = plan.get("actions", []) if isinstance(plan, dict) else []
    checked = guards.preflight(db, user.id, user, proposed)
    model_reply = str(plan.get("reply") or "Got it.") if isinstance(plan, dict) else "Got it."

    if checked["requires_confirmation"]:
        pending = _create_pending(db, user.id, text, checked)
        reply = _confirm_reply(checked)
        _save_exchange(db, user.id, text, reply, plan_id)
        _capture_trace(db, user, {
            "request_text": text,
            "context": context,
            "teacher_proposal": plan,
            "validated_actions": checked["actions"],
            "confirmation_status": "pending",
            "execution_receipt": [],
            "correction_status": "none",
            "provider": plan.get("provider", "fallback") if isinstance(plan, dict) else "fallback",
            "model": plan.get("model", "fallback") if isinstance(plan, dict) else "fallback",
            "latency_ms": plan.get("latency_ms") if isinstance(plan, dict) else None,
            "outcome": plan.get("outcome", "pending") if isinstance(plan, dict) else "pending",
            "lifecycle_status": "pending",
        })
        return {
            "status": "confirmation_required",
            "reply": reply,
            "actions": [],
            "pending_id": pending.id,
            "pending_summary": checked["summaries"],
            "undo_id": None,
            "warnings": _uniq(checked["issues"]),
            "student_shadow": shadow_report,
        }

    executed = act.execute(db, user.id, user, checked["actions"])
    _attach_created_task_ids(db, user.id, checked["inverse"], executed)
    reply = _ground_reply(model_reply, executed, checked["issues"])
    undo = _create_undo(
        db, user.id, "Last chat change", checked["inverse"], executed,
    )
    _save_exchange(db, user.id, text, reply, plan_id)
    _capture_trace(db, user, {
        "request_text": text,
        "context": context,
        "teacher_proposal": plan,
        "validated_actions": checked["actions"],
        "confirmation_status": "not_required",
        "execution_receipt": executed,
        "correction_status": "none",
        "provider": plan.get("provider", "fallback") if isinstance(plan, dict) else "fallback",
        "model": plan.get("model", "fallback") if isinstance(plan, dict) else "fallback",
        "latency_ms": plan.get("latency_ms") if isinstance(plan, dict) else None,
        "outcome": plan.get("outcome", "executed") if isinstance(plan, dict) else "executed",
        "lifecycle_status": "successful" if executed else "failed",
    })
    return {
        "status": "executed" if executed else "ok",
        "reply": reply,
        "actions": executed,
        "pending_id": None,
        "pending_summary": [],
        "undo_id": undo.id if undo else None,
        "warnings": _uniq(checked["issues"]),
        "student_shadow": shadow_report,
    }


def confirm_pending(db: Session, user: User, pending_id: int) -> dict:
    pending = db.scalar(select(PendingAction).where(
        PendingAction.id == pending_id,
        PendingAction.user_id == user.id,
    ))
    if pending is None:
        return {"status": "not_found", "reply": "That confirmation is no longer available.", "actions": []}
    if _is_expired(pending.expires_at):
        db.delete(pending)
        db.commit()
        return {"status": "expired", "reply": "That confirmation expired. Please ask again.", "actions": []}

    # Re-run preflight against current DB state. A task may have changed
    # since the proposal was generated; never execute a stale plan blindly.
    checked = guards.preflight(db, user.id, user, pending.actions)
    source_message = pending.source_message
    pending_actions = pending.actions
    db.delete(pending)
    db.commit()

    if not checked["actions"]:
        reply = "Nothing was changed. " + " ".join(checked["issues"])
        _save_exchange(db, user.id, f"[confirmed pending {pending_id}]", reply)
        _capture_trace(db, user, _trace_payload(
            source_message, None, pending_actions, "rejected", [], "rejected",
        ))
        return {
            "status": "rejected", "reply": reply, "actions": [],
            "pending_id": None, "pending_summary": [], "undo_id": None,
            "warnings": _uniq(checked["issues"]),
        }

    if checked["issues"]:
        # If resolution changed (for example the target was edited), the
        # confirmed summary no longer matches. Require a fresh confirmation.
        fresh = _create_pending(db, user.id, source_message, checked)
        reply = _confirm_reply(checked)
        _save_exchange(db, user.id, f"[confirmed pending {pending_id}]", reply)
        _capture_trace(db, user, _trace_payload(
            source_message, None, checked["actions"], "refreshed", [], "pending",
        ))
        return {
            "status": "confirmation_required", "reply": reply, "actions": [],
            "pending_id": fresh.id, "pending_summary": checked["summaries"],
            "undo_id": None, "warnings": _uniq(checked["issues"]),
        }

    executed = act.execute(db, user.id, user, checked["actions"])
    _attach_created_task_ids(db, user.id, checked["inverse"], executed)
    reply = _ground_reply("Confirmed.", executed, checked["issues"])
    undo = _create_undo(db, user.id, "Last confirmed change", checked["inverse"], executed)
    _save_exchange(db, user.id, f"[confirmed pending {pending_id}]", reply)
    _capture_trace(db, user, _trace_payload(
        source_message, None, checked["actions"], "confirmed", executed,
        "successful" if executed else "failed",
    ))
    return {
        "status": "executed" if executed else "nothing_executed",
        "reply": reply,
        "actions": executed,
        "pending_id": None,
        "pending_summary": [],
        "undo_id": undo.id if undo else None,
        "warnings": _uniq(checked["issues"]),
    }


def cancel_pending(db: Session, user: User, pending_id: int) -> dict:
    pending = db.scalar(select(PendingAction).where(
        PendingAction.id == pending_id,
        PendingAction.user_id == user.id,
    ))
    if pending is None:
        return {"status": "not_found", "reply": "That confirmation is no longer available.", "actions": []}
    source_message = pending.source_message
    pending_actions = pending.actions
    db.delete(pending)
    db.commit()
    reply = "Cancelled — nothing was changed."
    _save_exchange(db, user.id, f"[cancelled pending {pending_id}]", reply)
    _capture_trace(db, user, _trace_payload(
        source_message, None, pending_actions, "cancelled", [], "cancelled",
    ))
    return {
        "status": "cancelled", "reply": reply, "actions": [],
        "pending_id": None, "pending_summary": [], "undo_id": None, "warnings": [],
    }


def undo_last(db: Session, user: User, undo_id: int) -> dict:
    record = db.scalar(select(UndoRecord).where(
        UndoRecord.id == undo_id,
        UndoRecord.user_id == user.id,
    ))
    if record is None:
        return {"status": "not_found", "reply": "That undo is no longer available.", "actions": []}
    if _is_expired(record.expires_at):
        db.delete(record)
        db.commit()
        return {"status": "expired", "reply": "That undo window has expired.", "actions": []}
    inverse = record.inverse
    db.delete(record)  # one-shot: a second tap cannot replay it
    db.commit()
    undone = act.undo_inverse(db, user.id, user, inverse)
    if undone:
        reply = "Undone: " + " · ".join(_describe_undone(item) for item in undone)
        status = "undone"
    else:
        reply = "Nothing could be undone; the records may already have changed. Nothing else was changed."
        status = "nothing_undone"
    _save_exchange(db, user.id, f"[undo {undo_id}]", reply)
    _capture_trace(db, user, _trace_payload(
        f"[undo {undo_id}]", None, inverse, "confirmed", undone,
        "undone" if undone else "nothing_undone", correction_status="undo",
    ))
    return {
        "status": status, "reply": reply, "actions": undone,
        "pending_id": None, "pending_summary": [], "undo_id": None, "warnings": [],
    }


def _describe_undone(item: dict) -> str:
    t = item.get("type")
    if t == "task_deleted":
        return f"removed '{item.get('title', 'task')}'"
    if t == "task_restored":
        return f"restored '{item.get('title', 'task')}'"
    if t == "goal_deleted":
        return f"removed goal '{item.get('title', 'goal')}'"
    if t == "memory_restored":
        return f"restored memory '{item.get('key', 'memory')}'"
    if t == "notification_pref_restored":
        return "restored notification rule"
    if t == "settings_restored":
        return "restored settings: " + ", ".join(item.get("fields", []))
    return "reversed change"


# ---------------------------------------------------------------- fallback
def rule_fallback(text: str, ctx: dict) -> dict:
    """Deterministic mini-parser used when no LLM is reachable."""
    msg = text.lower().strip()
    today = date.fromisoformat(ctx["today"])
    schedule = ctx.get("today_schedule", [])
    study_today = next((s for s in schedule if s["category"] == "study"), None)

    # "I only studied for 30 minutes" / "wasted today's study time"
    m = re.search(r"(?:studied|worked|practiced).*?(\d+)\s*(?:min|minute)", msg)
    if m or "wasted" in msg or "only studied" in msg:
        mins = int(m.group(1)) if m else 0
        return {"reply": f"Noted - {mins} minutes of study today. It happens; the plan's still there tomorrow. "
                         "Want me to shift anything?",
                "actions": [{"type": "set_status", "match_title": study_today["title"] if study_today else "study",
                             "date": ctx["today"], "status": "partial" if mins else "skipped",
                             "actual_minutes": mins}]}

    if re.search(r"\b(completed|finished|done with)\b", msg):
        return {"reply": "Nice work - marked complete.",
                "actions": [{"type": "set_status", "match_title": schedule[0]["title"] if schedule else "",
                             "date": ctx["today"], "status": "completed"}]}

    # "I want to gain weight" / "my goal is ..."
    m = re.search(r"(?:i want to|my goal is to|goal:?)\s*(.+)", msg)
    if m and len(msg) < 120:
        goal = m.group(1).strip(" .")
        return {"reply": f"Love it - '{goal}' is now one of your goals. I'll keep it in mind when planning.",
                "actions": [{"type": "add_goal", "title": goal},
                            {"type": "remember", "kind": "goal", "key": goal.lower()[:40], "value": goal}]}

    # "move tomorrow's python session to 7 pm"
    m = re.search(r"move\s+(?:tomorrow'?s\s+|today'?s\s+)?(.+?)\s+to\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", msg)
    if m:
        title, start = m.group(1), _to_time(m.group(2), m.group(3), m.group(4))
        when = today + timedelta(days=1) if "tomorrow" in msg else today
        return {"reply": f"Moved your {title} session to {start}.",
                "actions": [{"type": "move_task", "match_title": title, "date": when.isoformat(), "start_time": start}]}

    # "add chest workout every monday at 6 pm" / "add python 6-7 pm tomorrow"
    m = re.search(r"add\s+(.+?)(?:\s+every\s+(\w+))?\s*(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s*[-–]\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?", msg)
    if m and re.search(r"\d\s*(am|pm)", msg):
        title = m.group(1).strip()
        start = _to_time(m.group(3), m.group(4), m.group(5))
        end = _to_time(m.group(6), m.group(7), m.group(8) or m.group(5)) if m.group(6) else _plus_hour(start)
        cat = ("workout" if any(w in title for w in ("workout", "gym", "chest", "leg", "arm", "back"))
               else "study" if any(w in title for w in ("study", "python", "math", "dsa", "java"))
               else "other")
        when = today
        if "tomorrow" in msg:
            when = today + timedelta(days=1)
        elif m.group(2):
            when = _next_weekday(today, m.group(2))
        recurring = "none"
        if m.group(2):
            recurring = f"weekdays:{when.weekday()}"
        return {"reply": f"Added '{title}' at {start} on {when.strftime('%A')}.",
                "actions": [{"type": "create_task", "title": title, "date": when.isoformat(),
                             "start_time": start, "end_time": end, "category": cat, "recurring": recurring}]}

    # "create my study schedule for next week" -> one session per day Mon-Sat next week
    if re.search(r"(create|make|build).*schedule", msg) and ("study" in msg or "next week" in msg):
        monday = today - timedelta(days=today.weekday()) + timedelta(days=7) if "next week" in msg else today - timedelta(days=today.weekday())
        actions = [{"type": "create_task", "title": "Python study", "date": (monday + timedelta(days=i)).isoformat(),
                    "start_time": "18:00", "end_time": "19:30", "category": "study",
                    "description": "Weekly study schedule", "recurring": "none"} for i in range(6)]
        return {"reply": "Done - I've scheduled Python study Mon-Sat next week, 6:00-7:30 PM. "
                         "Tell me if you want different days or times.",
                "actions": actions}

    # "turn off workout notifications on sundays" -> category/weekday-scoped pref
    cat_m = re.search(r"\b(study|workout|diet|work|personal|gym)\b", msg)
    wd_m = _weekday_num(msg)
    if "notification" in msg and cat_m and (wd_m is not None or "sunday" in msg or "weekday" in msg or "weekend" in msg):
        off = "turn off" in msg or "disable" in msg or "off" in msg
        cat = "workout" if cat_m.group(1) in ("workout", "gym") else cat_m.group(1)
        return {"reply": f"{cat.capitalize()} notifications {'off' if off else 'on'}"
                         f"{' on ' + ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'][wd_m] if wd_m is not None else ''}.",
                "actions": [{"type": "set_notification_pref", "category": cat, "weekday": wd_m, "enabled": not off}]}

    # "turn off workout notifications on sundays" / generic settings
    if "notification" in msg and ("off" in msg or "on" in msg):
        off = "turn off" in msg or "disable" in msg
        return {"reply": f"Notifications {'off' if off else 'on'}.",
                "actions": [{"type": "update_settings", "fields": {"notifications_enabled": not off}}]}

    # Plan-contextual questions (offline path): answer from what's stored.
    current_plan = ctx.get("current_plan")
    if current_plan:
        plan_tasks = ctx.get("plan_tasks", [])
        title = current_plan["title"]
        ord_m = re.search(r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
                          r"1st|2nd|3rd|4th|5th|6th|7th|8th|9th|10th)\b", msg)
        if ord_m and plan_tasks:
            words = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
                     "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
            w = ord_m.group(1)
            idx = words.get(w, int(w[0]) if w[0].isdigit() else 1) - 1
            if 0 <= idx < len(plan_tasks):
                target = plan_tasks[idx]["title"]
                if re.search(r"\b(complete|completed|done|finish|mark)\b", msg):
                    return {"reply": f"Marking '{target}' complete.",
                            "actions": [{"type": "set_status", "match_title": target,
                                         "date": plan_tasks[idx]["date"], "status": "completed"}]}
                listing = "; ".join(f"{i + 1}. {t['title']}" for i, t in enumerate(plan_tasks))
                return {"reply": f"In '{title}', the {w} item is '{target}'. "
                                 f"Your plan's tasks in order: {listing}. "
                                 "Start Ollama for a fuller explanation - I only describe "
                                 "what's actually stored in your plan, I won't invent items.",
                        "actions": []}
            return {"reply": f"'{title}' has {len(plan_tasks)} task(s); there is no {w} one. "
                             "I won't invent items that aren't in your plan.",
                    "actions": []}
        if re.search(r"\b(exercises|items|contents|what'?s in|explain|listed|stored)\b", msg):
            if plan_tasks:
                listing = "; ".join(f"{i + 1}. {t['title']}" for i, t in enumerate(plan_tasks))
            else:
                listing = "(no tasks stored yet)"
            notes_line = ""
            note_lines = [c for c in current_plan.get("contents", []) if "Note #" in c]
            if note_lines:
                notes_line = " Notes in this plan: " + "; ".join(note_lines)
            return {"reply": f"Here's what's actually stored in '{title}': {listing}.{notes_line} "
                             "Start Ollama (`ollama serve`) for guided explanations of each item.",
                    "actions": []}

    # Context-aware explanation fallback: tie the answer to today's session.
    ctx_line = (f"You're scheduled for '{study_today['title']}' today at {study_today['start']}. "
                if study_today else "")
    return {"reply": f"{ctx_line}I'm not fully initialized to chat right now, but I can still manage your tasks, goals, and settings. "
                     "Try: 'add a task', 'list my goals', or 'disable notifications'.",
            "actions": []}


def _to_time(h, mi, ap) -> str:
    h = int(h); mi = int(mi or 0)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}"


def _plus_hour(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return f"{(h + 1) % 24:02d}:{m:02d}"


def _next_weekday(today: date, name: str) -> date:
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if name not in names:
        return today
    delta = (names.index(name) - today.weekday()) % 7
    return today + timedelta(days=delta or 7) if delta == 0 else today + timedelta(days=delta)


def _weekday_num(msg: str) -> int | None:
    for i, name in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
        if name in msg or name.rstrip("day") in msg:
            return i
    if "weekend" in msg:
        return None
    return None
