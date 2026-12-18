"""Recursive plan tree logic: CRUD, safe moves, progress rollups.

A plan is a container in an unbounded-depth tree (self-referential
``parent_id``). Plans contain child plans, tasks (``Task.plan_id``) and
notes (``Note.plan_id``). Every operation is ownership-checked: a plan or
parent belonging to another user is indistinguishable from nonexistent.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Note, Plan, Status, Task

DONE = (Status.completed, Status.partial)


class PlanError(ValueError):
    """User-facing validation error (rendered as HTTP 422 by the router)."""


def owned_plan(db: Session, plan_id: int, user_id: int) -> Plan | None:
    plan = db.get(Plan, plan_id)
    if plan is None or plan.user_id != user_id:
        return None
    return plan


def root_plans(db: Session, user_id: int) -> list[Plan]:
    return db.scalars(
        select(Plan).where(Plan.user_id == user_id, Plan.parent_id.is_(None))
        .order_by(Plan.sort_order, Plan.title, Plan.id)
    ).all()


def all_plans(db: Session, user_id: int) -> list[Plan]:
    """Every plan the user owns (any depth), for alarm resync flattening."""
    return db.scalars(
        select(Plan).where(Plan.user_id == user_id)
        .order_by(Plan.parent_id, Plan.sort_order, Plan.title, Plan.id)
    ).all()


def ancestors(db: Session, plan: Plan) -> list[Plan]:
    """Root-first chain of ancestors (excludes the plan itself)."""
    out, seen, cur = [], {plan.id}, plan.parent
    while cur is not None and cur.id not in seen:
        out.append(cur)
        seen.add(cur.id)
        cur = cur.parent
    return list(reversed(out))


def breadcrumbs(db: Session, plan: Plan) -> list[dict]:
    return [{"id": p.id, "title": p.title} for p in ancestors(db, plan)]


def is_valid_parent(db: Session, user_id: int, plan: Plan | None, parent_id: int | None) -> None:
    """Reject cross-user parents and cycles (parent inside the plan's own
    subtree, which includes the plan itself)."""
    if parent_id is None:
        return
    parent = owned_plan(db, parent_id, user_id)
    if parent is None:
        raise PlanError("Parent plan not found.")
    if plan is None:
        return
    if parent_id == plan.id:
        raise PlanError("A plan cannot be its own parent.")
    cur: Plan | None = parent
    seen: set[int] = set()
    while cur is not None and cur.id not in seen:
        if cur.id == plan.id:
            raise PlanError("Moving this plan there would create a cycle.")
        seen.add(cur.id)
        cur = cur.parent


def progress_map(db: Session, user_id: int) -> dict[int, tuple[int, int]]:
    """plan_id -> (done, total) over the plan's whole subtree, one O(n) pass:
    each task rolls up through its ancestor chain."""
    plans = {p.id: p for p in db.scalars(select(Plan).where(Plan.user_id == user_id)).all()}
    counts: dict[int, list[int]] = {pid: [0, 0] for pid in plans}
    tasks = db.scalars(
        select(Task).where(Task.user_id == user_id, Task.plan_id.is_not(None))
    ).all()
    for t in tasks:
        done = 1 if t.status in DONE else 0
        cur_id = t.plan_id
        seen: set[int] = set()
        while cur_id in plans and cur_id not in seen:
            seen.add(cur_id)
            counts[cur_id][0] += done
            counts[cur_id][1] += 1
            cur_id = plans[cur_id].parent_id
    return {pid: (c[0], c[1]) for pid, c in counts.items()}


def delete_plan(db: Session, plan: Plan) -> dict:
    """Delete a plan subtree. ORM cascade removes descendant plans, their
    tasks and notes; messages keep plan_id dangling-safe (FK on some DBs
    would block, so clear them first)."""
    ids: set[int] = set()
    stack = [plan]
    while stack:
        cur = stack.pop()
        if cur.id in ids:
            continue
        ids.add(cur.id)
        stack.extend(cur.children)
    from ..models import Message
    msgs = db.scalars(select(Message).where(Message.plan_id.in_(ids))).all()
    for m in msgs:
        m.plan_id = None
    db.delete(plan)
    db.commit()
    return {"deleted": plan.id, "subtree_plans": len(ids)}


def check_task_plan(db: Session, user_id: int, plan_id: int | None) -> None:
    if plan_id is not None and owned_plan(db, plan_id, user_id) is None:
        raise PlanError("Plan not found.")


def owned_note(db: Session, note_id: int, user_id: int) -> Note | None:
    note = db.get(Note, note_id)
    if note is None or note.user_id != user_id:
        return None
    return note


def subtree_tasks(db: Session, plan: Plan) -> list[Task]:
    """All tasks anywhere under this plan (recursive), date-ordered."""
    ids: set[int] = set()
    stack = [plan]
    while stack:
        cur = stack.pop()
        if cur.id in ids:
            continue
        ids.add(cur.id)
        stack.extend(cur.children)
    return db.scalars(
        select(Task).where(Task.plan_id.in_(ids)).order_by(Task.date, Task.start_time)
    ).all()
