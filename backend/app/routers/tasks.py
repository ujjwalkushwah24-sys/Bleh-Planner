from datetime import date
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Category, Task, User
from ..schemas import ALERT_FIELDS, TaskCreate, TaskOut, TaskUpdate, task_out
from ..security import get_current_user
from ..services import planner
from ..services import plans as plan_svc
from pydantic import BaseModel

router = APIRouter(prefix="/tasks", tags=["tasks"])
log = logging.getLogger(__name__)

class TaskReorder(BaseModel):
    task_ids: list[int]

@router.put("/reorder")
def reorder_tasks(
    body: TaskReorder,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    for i, task_id in enumerate(body.task_ids):
        task = _owned_task(task_id, current_user.id, db)
        task.sort_order = i
    db.commit()
    return {"ok": True}

def _owned_task(task_id: int, user_id: int, db: Session) -> Task:
    task = db.get(Task, task_id)
    if task is None or task.user_id != user_id:
        raise HTTPException(404, "task not found")
    return task


def _check_plan(db: Session, user_id: int, plan_id: int | None) -> None:
    try:
        plan_svc.check_task_plan(db, user_id, plan_id)
    except plan_svc.PlanError as e:
        raise HTTPException(422, str(e))


@router.post("", response_model=TaskOut)
def create_task(
    body: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _check_plan(db, current_user.id, body.plan_id)
    task = planner.create_task(db, current_user.id, **body.model_dump())
    return task_out(db, task, current_user)


@router.get("", response_model=list[TaskOut])
def list_tasks(
    start: date,
    end: date,
    category: Category | None = None,
    plan_id: int | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if end < start:
        raise HTTPException(422, "end must be on or after start")
    tasks = planner.list_tasks(db, current_user.id, start, end, category, plan_id)
    return [task_out(db, t, current_user) for t in tasks]


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    body: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = _owned_task(task_id, current_user.id, db)
    # model_fields_set distinguishes absent (leave untouched) from explicit
    # null (reset alert override to inherit / detach from plan).
    provided = body.model_fields_set
    data = body.model_dump(exclude_unset=True)
    if "plan_id" in provided:
        _check_plan(db, current_user.id, body.plan_id)
        task.plan_id = body.plan_id
    for key, value in data.items():
        if key == "plan_id" or key in ALERT_FIELDS:
            continue
        if value is not None:
            setattr(task, key, value)
    for f in ALERT_FIELDS:
        if f in provided:
            setattr(task, f, data.get(f))  # explicit value, or None = inherit
    db.commit()
    db.refresh(task)
    return task_out(db, task, current_user)


@router.delete("/{task_id}")
def delete_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    task = _owned_task(task_id, current_user.id, db)
    planner.delete_task(db, task)
    return {"deleted": task_id}
