import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import (
    TokenOut, TrainingConsentIn, TrainingConsentOut, UserCreate, UserLogin, UserOut, UserUpdate,
)
from ..security import create_access_token, get_current_user, hash_password, verify_password
from ..services.traces import TRACE_CONSENT_VERSION, delete_training_traces, export_training_traces

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "email already registered")
    user = User(name=body.name, email=email, hashed_password=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"access_token": create_access_token(user.id), "token_type": "bearer", "user": user}


@router.post("/login", response_model=TokenOut)
def login(body: UserLogin, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    # Run a password check even when the account is absent/legacy, then return
    # the same generic error so login does not reveal registered emails.
    is_valid = user is not None and verify_password(body.password, user.hashed_password)

    if not is_valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    if user.firebase_uid and settings.firebase_auth_enabled:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Account is linked to Firebase. Use Google sign-in instead."
        )

    return {"access_token": create_access_token(user.id), "token_type": "bearer", "user": user}


@router.get("/me", response_model=UserOut)
def get_current(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me/training-consent", response_model=TrainingConsentOut)
def update_training_consent(
    body: TrainingConsentIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    current_user.training_consent = body.enabled
    if body.enabled:
        current_user.training_consent_version = TRACE_CONSENT_VERSION
        current_user.training_consent_at = datetime.now(timezone.utc)
    else:
        current_user.training_consent_version = None
        current_user.training_consent_at = None
        delete_training_traces(db, current_user.id)
    db.commit()
    return TrainingConsentOut(
        enabled=current_user.training_consent,
        version=current_user.training_consent_version,
        consented_at=current_user.training_consent_at.isoformat() if current_user.training_consent_at else None,
    )


@router.get("/me/training-traces/export")
def export_my_training_traces(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not current_user.training_consent:
        raise HTTPException(404, "training traces are not enabled")
    with tempfile.TemporaryDirectory(prefix="ai-planner-traces-") as directory:
        manifest = export_training_traces(db, current_user.id, directory)
        return {
            "manifest": manifest,
            "records": json.loads(Path(manifest["data_path"]).read_text(encoding="utf-8")),
        }


@router.delete("/me/training-traces")
def delete_my_training_traces(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"deleted": delete_training_traces(db, current_user.id)}


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, current_user: User = Depends(get_current_user)):
    if current_user.id != user_id:
        raise HTTPException(403, "Cannot access another user's profile")
    return current_user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.id != user_id:
        raise HTTPException(403, "Cannot update another user's profile")
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(current_user, key, value)
    db.commit()
    db.refresh(current_user)
    return current_user
