"""Deterministic proactive check-ins.

The Android app asks for due nudges and shows at most one notification.
A check-in is only *recorded as sent* when the client acks it after the
notification actually posted (ack_check_in) — due_check_ins is a pure
peek, so a notify-side failure can never silently consume a check-in.
"""
from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Message, Task, Plan, Status

def respond_check_in(db: Session, user_id: int, task_id: int, on_date: date, status: Status) -> bool:
    task = db.get(Task, task_id)
    if task is None or task.user_id != user_id:
        return False
    task.status = status
    db.commit()
    return True

def due_plan_reminders(db: Session, user_id: int) -> list[dict]:
    # 6 AM reminder logic for undated plans
    now = datetime.now()
    if now.hour < 6:
        return []

    # Plans that are undated and not completed (or maybe just check for today?)
    # "6 AM Plan reminder logic: Implement for undated plans."
    # Let's assume undated plans that haven't been reminded today.

    plans = db.scalars(
        select(Plan).where(Plan.user_id == user_id, Plan.scheduled_date.is_(None))
    ).all()

    # Implementation depends on how we track "reminded".
    # Maybe check messages for "[plan-reminder:plan_id date:today]"

    return [] # Placeholder, need to check how to track reminders


def due_check_ins(db: Session, user_id: int, limit: int = 1) -> list[dict]:
    now = datetime.now()
    today_tasks = db.scalars(
        select(Task)
        .where(Task.user_id == user_id, Task.date == date.today(), Task.status == "pending")
        .order_by(Task.end_time)
    ).all()
    due = [task for task in today_tasks if datetime.combine(task.date, task.end_time) <= now]
    if not due:
        return []

    # Skip tasks that already got a check-in (else the earliest sent task
    # would block every later one forever).
    sent_markers = set(
        row[0]
        for row in db.execute(
            select(Message.content).where(
                Message.user_id == user_id,
                Message.role == "assistant",
                Message.content.startswith("[check-in task:"),
            )
        ).all()
    )
    task = next(
        (
            t
            for t in due
            if f"[check-in task:{t.id} date:{t.date.isoformat()}]" not in " ".join(sent_markers)
        ),
        None,
    )
    if task is None:
        return []
    marker = f"[check-in task:{task.id} date:{task.date.isoformat()}]"

    message = (
        f"Hi — I noticed your '{task.title}' session should have finished. "
        "Did you complete it, partially complete it, or skip it? Just tell me naturally, "
        "for example 'I studied for 30 minutes'."
    )
    # Peek only: NOT recorded here. The client acks after the
    # notification actually posted, so a notify failure leaves the
    # check-in due and it retries on the next tick instead of vanishing.
    return [
        {
            "task_id": task.id,
            "title": task.title,
            "date": task.date.isoformat(),
            "end_time": task.end_time.strftime("%H:%M"),
            "message": message,
        }
    ][:limit]


def ack_check_in(db: Session, user_id: int, task_id: int, on_date: date) -> bool:
    """Record a check-in as sent, called by the client only AFTER the
    notification posted. Idempotent: a repeat ack for the same task/date
    is a no-op success. Returns False when the task doesn't exist or
    belongs to another user (caller maps that to 404).
    """
    task = db.get(Task, task_id)
    if task is None or task.user_id != user_id:
        return False
    marker = f"[check-in task:{task.id} date:{on_date.isoformat()}]"
    already = db.scalar(
        select(Message.id).where(
            Message.user_id == user_id,
            Message.role == "assistant",
            Message.content.startswith(marker),
        )
    )
    if already is None:
        db.add(Message(user_id=user_id, role="assistant", content=marker))
        db.commit()
    return True
