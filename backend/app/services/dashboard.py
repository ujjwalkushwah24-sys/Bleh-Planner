from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Task, Status
from . import ml_insights

DONE = (Status.completed, Status.partial)


def _series(db: Session, user_id: int, days: int, end: date | None = None) -> list[dict]:
    end = end or date.today()
    start = end - timedelta(days=days - 1)
    tasks = db.scalars(select(Task).where(Task.user_id == user_id, Task.date >= start)).all()
    by_day: dict[date, list[Task]] = defaultdict(list)
    for t in tasks:
        by_day[t.date].append(t)
    series = []
    for i in range(days):
        d = start + timedelta(days=i)
        day_tasks = by_day.get(d, [])
        done = sum(1 for t in day_tasks if t.status in DONE)
        series.append({
            "date": d.isoformat(),
            "planned": len(day_tasks),
            "completed": done,
            "completion_percent": round(done / len(day_tasks) * 100, 1) if day_tasks else 0.0,
        })
    return series


def build(db: Session, user_id: int, end: date | None = None) -> dict:
    # `end` = anchor (last day of every window). None defaults to today, so
    # existing clients are unaffected; the Android dashboard pages history
    # by passing earlier anchors.
    tasks = db.scalars(select(Task).where(Task.user_id == user_id)).all()
    resolved = [t for t in tasks if t.status != Status.pending]
    overall = round(sum(1 for t in resolved if t.status in DONE) / len(resolved) * 100, 1) if resolved else 0.0

    by_cat: dict[str, list[Task]] = defaultdict(list)
    for t in tasks:
        by_cat[t.category.value].append(t)
    category_breakdown = {
        cat: {"planned": len(v), "completed": sum(1 for t in v if t.status in DONE)}
        for cat, v in by_cat.items()
    }

    ml = ml_insights.analyse(db, user_id)
    insights = ml["insights"]
    # Summary = a human sentence built from the numbers; insights stay the
    # detailed bullets. (Previously the summary was insights[:2] verbatim,
    # so the UI printed the same lines twice.)
    # Same denominator as `overall` (resolved tasks only), or the prose
    # contradicts the percent (102 of 248 is not 83.6%).
    done = sum(1 for t in resolved if t.status in DONE)
    summary = (f"You've completed {done} of {len(resolved)} sessions you've "
               f"finished marking ({overall}% overall). Strongest patterns below."
               if resolved else
               "No activity yet - once you mark a few sessions complete, your summary will appear here.")

    anchor = end or date.today()
    return {
        "daily": _series(db, user_id, 1, anchor),
        "weekly": _series(db, user_id, 7, anchor),
        "monthly": _series(db, user_id, 30, anchor),
        "completion_percent": overall,
        "category_breakdown": category_breakdown,
        "insights": insights,
        "ai_summary": summary,
        "anchor": anchor.isoformat(),
    }
