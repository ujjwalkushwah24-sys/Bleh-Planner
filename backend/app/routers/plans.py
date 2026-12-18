"""Plan tree + notes API. All endpoints JWT-authenticated and
ownership-scoped: another user's plan is indistinguishable from missing."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Note, Plan, User
from ..schemas import (
    ALERT_FIELDS, NoteCreate, NoteOut, NoteUpdate,
    PlanCreate, PlanOut, PlanUpdate, plan_out,
)
from ..security import get_current_user
from ..services import plans as plan_svc

router = APIRouter(prefix="/plans", tags=["plans"])


def _owned(plan_id: int, user_id: int, db: Session) -> Plan:
    plan = plan_svc.owned_plan(db, plan_id, user_id)
    if plan is None:
        raise HTTPException(404, "plan not found")
    return plan


def _apply_alerts(obj, fields: dict, *, explicit_nulls: set[str]) -> None:
    """Apply alert overrides. Keys present in the body with null = reset to
    inherit; absent keys = untouched. Non-alert fields never reach here."""
    for f in ALERT_FIELDS:
        if f in fields:
            setattr(obj, f, fields[f])
        elif f in explicit_nulls:
            setattr(obj, f, None)


@router.post("", response_model=PlanOut)
def create_plan(body: PlanCreate, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    try:
        plan_svc.is_valid_parent(db, current_user.id, None, body.parent_id)
    except plan_svc.PlanError as e:
        raise HTTPException(422, str(e))
    data = body.model_dump()
    plan = Plan(user_id=current_user.id, **data)
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan_out(db, plan, current_user, progress=plan_svc.progress_map(db, current_user.id),
                    breadcrumbs=plan_svc.breadcrumbs(db, plan))


@router.get("", response_model=list[PlanOut])
def list_plans(scope: str = "roots", current_user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    # Default roots-only (Planner UI). scope=all flattens the tree for
    # alarm resync, which must arm nested plans' own reminders too.
    progress = plan_svc.progress_map(db, current_user.id)
    plans = (plan_svc.all_plans(db, current_user.id) if scope == "all"
             else plan_svc.root_plans(db, current_user.id))
    return [plan_out(db, p, current_user, progress=progress) for p in plans]


@router.get("/notes", response_model=list[NoteOut])
def list_notes(plan_id: int | None = None, current_user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    q = select(Note).where(Note.user_id == current_user.id).order_by(Note.sort_order, Note.id)
    if plan_id is not None:
        _owned(plan_id, current_user.id, db)
        q = q.where(Note.plan_id == plan_id)
    return db.scalars(q).all()


@router.get("/{plan_id}", response_model=PlanOut)
def get_plan(plan_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    plan = _owned(plan_id, current_user.id, db)
    return plan_out(db, plan, current_user, progress=plan_svc.progress_map(db, current_user.id),
                    breadcrumbs=plan_svc.breadcrumbs(db, plan))


@router.patch("/{plan_id}", response_model=PlanOut)
def update_plan(plan_id: int, body: PlanUpdate, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    plan = _owned(plan_id, current_user.id, db)
    # model_fields_set distinguishes "absent" from "explicitly null", which
    # is what makes reset-to-inherit and move-to-root possible.
    provided = body.model_fields_set
    data = body.model_dump(exclude_unset=True)
    if "parent_id" in provided:
        try:
            plan_svc.is_valid_parent(db, current_user.id, plan, body.parent_id)
        except plan_svc.PlanError as e:
            raise HTTPException(422, str(e))
        plan.parent_id = body.parent_id
    # Only genuinely nullable columns accept explicit null (= clear, e.g.
    # removing a plan's schedule); other fields ignore nulls rather than
    # violating NOT NULL constraints (description clears via "").
    nullable = ("scheduled_date", "start_time")
    for key in ("title", "description", "objective", "category", "scheduled_date", "start_time", "sort_order"):
        if key in provided and (data.get(key) is not None or key in nullable):
            setattr(plan, key, data[key])
    _apply_alerts(plan, {k: v for k, v in data.items() if k in ALERT_FIELDS},
                  explicit_nulls={f for f in ALERT_FIELDS if f in provided and data.get(f) is None})
    db.commit()
    db.refresh(plan)
    return plan_out(db, plan, current_user, progress=plan_svc.progress_map(db, current_user.id),
                    breadcrumbs=plan_svc.breadcrumbs(db, plan))


@router.delete("/{plan_id}")
def delete_plan(plan_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    plan = _owned(plan_id, current_user.id, db)
    return plan_svc.delete_plan(db, plan)


# --------------------------------------------------------------------- notes
@router.post("/notes", response_model=NoteOut)
def create_note(body: NoteCreate, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    if body.plan_id is not None:
        _owned(body.plan_id, current_user.id, db)
    note = Note(user_id=current_user.id, **body.model_dump())
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


@router.patch("/notes/{note_id}", response_model=NoteOut)
def update_note(note_id: int, body: NoteUpdate, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    note = plan_svc.owned_note(db, note_id, current_user.id)
    if note is None:
        raise HTTPException(404, "note not found")
    provided = body.model_fields_set
    data = body.model_dump(exclude_unset=True)
    if "plan_id" in provided:
        if body.plan_id is not None:
            _owned(body.plan_id, current_user.id, db)
        note.plan_id = body.plan_id
    for key in ("title", "content", "sort_order"):
        if key in provided and data.get(key) is not None:
            setattr(note, key, data[key])
    db.commit()
    db.refresh(note)
    return note


@router.delete("/notes/{note_id}")
def delete_note(note_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = plan_svc.owned_note(db, note_id, current_user.id)
    if note is None:
        raise HTTPException(404, "note not found")
    db.delete(note)
    db.commit()
    return {"deleted": note_id}
