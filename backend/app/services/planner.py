"""Planner business logic: CRUD, recurrence expansion, status tracking.

The LLM never touches this directly - the chat engine translates LLM
actions into calls here, after validation.
"""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Task, Category

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def expand_recurrence(base: date, recurring: str, horizon_days: int = 30) -> list[date]:
    """Dates a recurring task should also exist on (excludes the base date)."""
    if recurring in ("", "none"):
        return []
    out, d = [], base
    for _ in range(horizon_days):
        d += timedelta(days=1)
        if recurring == "daily":
            out.append(d)
        elif recurring == "weekly" and d.weekday() == base.weekday():
            out.append(d)
        elif recurring == "monthly" and d.day == base.day:
            out.append(d)
        elif recurring.startswith("weekdays:"):  # e.g. "weekdays:0,2,4" Monday=0
            if d.weekday() in {int(x) for x in recurring.split(":", 1)[1].split(",") if x.strip()}:
                out.append(d)
    return out


def create_task(db: Session, user_id: int, **kw) -> Task:
    task = Task(user_id=user_id, **kw)
    db.add(task)
    db.flush()
    for d in expand_recurrence(kw["date"], kw.get("recurring", "none")):
        db.add(Task(user_id=user_id, **{**kw, "date": d}))
    db.commit()
    db.refresh(task)
    return task


def find_task(db: Session, user_id: int, match_title: str, on: date | None = None) -> Task | None:
    q = select(Task).where(Task.user_id == user_id, Task.title.ilike(f"%{match_title}%"))
    if on:
        q = q.where(Task.date == on)
    return db.scalars(q.order_by(Task.date, Task.start_time)).first()


def list_tasks(db: Session, user_id: int, start: date, end: date, category: Category | None = None,
               plan_id: int | None = None) -> list[Task]:
    q = (select(Task).where(Task.user_id == user_id, Task.date.between(start, end))
         .order_by(Task.date, Task.start_time))
    if category:
        q = q.where(Task.category == category)
    if plan_id is not None:
        q = q.where(Task.plan_id == plan_id)
    return db.scalars(q).all()


def delete_task(db: Session, task: Task) -> None:
    db.delete(task)
    db.commit()
