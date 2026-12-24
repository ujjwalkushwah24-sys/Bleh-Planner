from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Goal, User
from ..schemas import (
    ChatRequest, ChatResponse, CheckInAckRequest, CheckInRespondRequest,
    DashboardOut, GoalCreate, GoalOut
)
from ..security import get_current_user
from ..services import chat as chat_svc
from ..services import dashboard as dash_svc
from ..services import proactive

goals_router = APIRouter(prefix="/goals", tags=["goals"])
chat_router = APIRouter(tags=["chat"])
dash_router = APIRouter(tags=["dashboard"])


@goals_router.post("", response_model=GoalOut)
def create_goal(
    body: GoalCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    goal = Goal(user_id=current_user.id, **body.model_dump())
    db.add(goal)
    db.commit()
    db.refresh(goal)
    return goal


@goals_router.get("", response_model=list[GoalOut])
def list_goals(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Goal).where(Goal.user_id == current_user.id)).all()


@chat_router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.user_id is not None and body.user_id != current_user.id:
        raise HTTPException(403, "Cannot chat as another user")
    return await chat_svc.handle_message(db, current_user, body.message, plan_id=body.plan_id)


@chat_router.post("/chat/{pending_id}/confirm", response_model=ChatResponse)
def confirm_chat(
    pending_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_svc.confirm_pending(db, current_user, pending_id)


@chat_router.post("/chat/{pending_id}/cancel", response_model=ChatResponse)
def cancel_chat(
    pending_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_svc.cancel_pending(db, current_user, pending_id)


@chat_router.post("/chat/{undo_id}/undo", response_model=ChatResponse)
def undo_chat(
    undo_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_svc.undo_last(db, current_user, undo_id)


@chat_router.get("/chat/plan/{plan_id}")
def plan_chat_history(
    plan_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Recoverable conversation for one plan (owned plans only)."""
    from ..models import Message
    from ..services import plans as plan_svc
    if plan_svc.owned_plan(db, plan_id, current_user.id) is None:
        raise HTTPException(404, "plan not found")
    msgs = db.scalars(
        select(Message).where(
            Message.user_id == current_user.id, Message.plan_id == plan_id
        ).order_by(Message.id).limit(200)
    ).all()
    return {"messages": [
        {"id": m.id, "role": m.role, "content": m.content,
         "created_at": m.created_at.isoformat() if m.created_at else None}
        for m in msgs
    ]}


@dash_router.get("/dashboard/{user_id}", response_model=DashboardOut)
def dashboard(
    user_id: int,
    end: date | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.id != user_id:
        raise HTTPException(403, "Cannot access another user's dashboard")
    return dash_svc.build(db, user_id, end=end)


@dash_router.get("/check-ins")
def check_ins(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Pure peek — sending is recorded only via POST /check-ins/ack, after
    # the client actually displayed the notification.
    return {"check_ins": proactive.due_check_ins(db, current_user.id)}


@dash_router.post("/check-ins/ack")
def ack_check_in(
    body: CheckInAckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not proactive.ack_check_in(db, current_user.id, body.task_id, body.date):
        raise HTTPException(404, "task not found")
    return {"ok": True}


@dash_router.post("/check-ins/respond")
def respond_check_in(
    body: CheckInRespondRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not proactive.respond_check_in(db, current_user.id, body.task_id, body.date, body.status):
        raise HTTPException(404, "task not found")
    return {"ok": True}
