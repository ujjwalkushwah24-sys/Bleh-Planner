"""Long-term memory + the context window handed to the LLM on every turn."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Memory, Message, Goal, Plan, Task, NotificationPref
from . import plans as plan_svc

# Context budget caps: deep/wide plans render progressively, never unbounded.
PLAN_CONTEXT_MAX_ITEMS = 120
PLAN_CONTEXT_MAX_DEPTH = 12


def remember(db: Session, user_id: int, kind: str, key: str, value: str) -> Memory:
    mem = db.scalar(select(Memory).where(Memory.user_id == user_id, Memory.kind == kind, Memory.key == key))
    if mem:
        mem.value = value
    else:
        mem = Memory(user_id=user_id, kind=kind, key=key, value=value)
        db.add(mem)
    db.commit()
    return mem


def plan_context(db: Session, user_id: int, plan_id: int) -> dict | None:
    """Render the plan subtree in display order for the LLM.

    Items are numbered depth-first (plans expanded in place, then tasks by
    date/time, then notes in sort order) so ordinal references like
    "the second exercise" resolve against exactly this ordering. Rendering
    stops at PLAN_CONTEXT_MAX_ITEMS / PLAN_CONTEXT_MAX_DEPTH and says so.
    Returns None when the plan does not belong to this user.
    """
    plan = plan_svc.owned_plan(db, plan_id, user_id)
    if plan is None:
        return None
    lines: list[str] = []
    counter = {"n": 0}

    def emit(text: str) -> bool:
        if counter["n"] >= PLAN_CONTEXT_MAX_ITEMS:
            return False
        counter["n"] += 1
        lines.append(text)
        return True

    def walk(node: Plan, depth: int, prefix: str) -> None:
        if depth > PLAN_CONTEXT_MAX_DEPTH:
            lines.append(f"{prefix}… (deeper levels omitted)")
            return
        for child in node.children:
            if not emit(f"{prefix}▸ Sub-plan #{counter['n'] + 1}: {child.title}"):
                return
            walk(child, depth + 1, prefix + "  ")
            if counter["n"] >= PLAN_CONTEXT_MAX_ITEMS:
                return
        for t in node.tasks:
            if not emit(f"{prefix}- Task #{counter['n'] + 1}: {t.title} "
                        f"({t.date.isoformat()} {t.start_time.strftime('%H:%M')}–{t.end_time.strftime('%H:%M')}, "
                        f"{t.category.value}, {t.status.value})"):
                return
        for nt in node.notes:
            label = nt.title or "(note)"
            if not emit(f"{prefix}✎ Note #{counter['n'] + 1}: {label}: {nt.content[:300]}"):
                return

    walk(plan, 1, "")
    truncated = counter["n"] >= PLAN_CONTEXT_MAX_ITEMS
    return {
        "plan_id": plan.id,
        "title": plan.title,
        "description": plan.description or "",
        "objective": plan.objective or "",
        "category": plan.category.value,
        "ancestors": [p.title for p in plan_svc.ancestors(db, plan)],
        "contents": lines,
        "truncated": truncated,
    }


def build_context(db: Session, user_id: int, user, plan_id: int | None = None) -> dict:
    today = date.today()
    today_tasks = db.scalars(
        select(Task).where(Task.user_id == user_id, Task.date == today).order_by(Task.start_time)
    ).all()
    goals = db.scalars(select(Goal).where(Goal.user_id == user_id, Goal.active.is_(True))).all()
    memories = db.scalars(select(Memory).where(Memory.user_id == user_id)).all()
    notif_prefs = db.scalars(select(NotificationPref).where(NotificationPref.user_id == user_id)).all()
    recent_q = select(Message).where(Message.user_id == user_id)
    if plan_id is not None:
        # Per-plan history: that plan's conversation (most recent 10).
        recent_q = recent_q.where(Message.plan_id == plan_id)
    recent = db.scalars(recent_q.order_by(Message.id.desc()).limit(10)).all()
    ctx = {
        "today": today.isoformat(),
        "weekday": today.strftime("%A"),
        "user_name": user.name,
        "settings": {
            "theme": user.theme,
            "notifications_enabled": user.notifications_enabled,
            "alarm_ringtone": user.alarm_ringtone,
            "notification_ringtone": user.notification_ringtone,
        },
        "active_goals": [g.title for g in goals],
        "memories": {f"{m.kind}:{m.key}": m.value for m in memories},
        "notification_rules": [{"category": p.category, "weekday": p.weekday, "enabled": p.enabled} for p in notif_prefs],
        "today_schedule": [
            {"title": t.title, "start": t.start_time.strftime("%H:%M"),
             "end": t.end_time.strftime("%H:%M"), "category": t.category.value, "status": t.status.value}
            for t in today_tasks
        ],
        "recent_conversation": [
            {"role": m.role, "content": m.content} for m in reversed(recent)
        ],
    }
    if plan_id is not None:
        pc = plan_context(db, user_id, plan_id)
        if pc is not None:
            ctx["current_plan"] = pc
    return ctx
