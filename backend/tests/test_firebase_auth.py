import os
import sys
from datetime import date, datetime, time, timezone

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("JWT_SECRET", "test-secret-for-firebase-auth-1234567890")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_firebase_auth.db")

from app.db import Base
from app.models import Message, Plan, Task, User
from app.security import create_access_token, get_current_user, hash_password
from app.services.firebase_auth import (
    FirebaseAuthError,
    FirebaseClaims,
    find_or_link_firebase_user,
)


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'firebase.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def claims(uid="firebase-uid", email="person@example.com", **extra):
    return FirebaseClaims(
        uid=uid,
        email=email,
        email_verified=extra.pop("email_verified", True),
        project_id=extra.pop("project_id", None),
        disabled=extra.pop("disabled", False),
        deleted=extra.pop("deleted", False),
        **extra,
    )


def test_existing_user_links_without_changing_numeric_id_or_owned_rows(db):
    user = User(
        name="Existing",
        email="person@example.com",
        hashed_password=hash_password("correct horse battery staple"),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(user)
    db.flush()
    plan = Plan(user_id=user.id, title="Keep plan", created_at=datetime.now(timezone.utc).replace(tzinfo=None))
    db.add(plan)
    db.flush()
    db.add(Message(user_id=user.id, role="user", content="Keep message"))
    db.add(Task(user_id=user.id, title="Keep task", date=date(2026, 12, 18), start_time=time(9), end_time=time(10)))
    db.commit()
    original_id = user.id

    linked = find_or_link_firebase_user(db, claims())

    assert linked.id == original_id
    assert linked.firebase_uid == "firebase-uid"
    assert linked.firebase_linked_at is not None
    assert db.scalar(select(Plan).where(Plan.user_id == original_id)).title == "Keep plan"
    assert db.scalar(select(Message).where(Message.user_id == original_id)).content == "Keep message"
    assert db.scalar(select(Task).where(Task.user_id == original_id)).title == "Keep task"


def test_new_verified_firebase_user_is_created_once(db):
    first = find_or_link_firebase_user(db, claims(uid="new-uid", email="new@example.com"))
    db.commit()
    second = find_or_link_firebase_user(db, claims(uid="new-uid", email="new@example.com"))

    assert first.id == second.id
    assert second.hashed_password is None
    assert len(db.scalars(select(User).where(User.email == "new@example.com")).all()) == 1


@pytest.mark.parametrize(
    "bad_claims",
    [
        claims(email_verified=False),
        claims(email=None),
        claims(uid="", email="missing-uid@example.com"),
        claims(disabled=True),
        claims(deleted=True),
    ],
)
def test_invalid_firebase_identity_fails_closed_without_mutation(db, bad_claims):
    with pytest.raises(FirebaseAuthError):
        find_or_link_firebase_user(db, bad_claims)
    assert db.scalar(select(User)) is None


def test_uid_collision_and_duplicate_normalized_email_fail_closed(db):
    first = User(name="One", email="one@example.com", firebase_uid="same-uid")
    second = User(name="Two", email="two@example.com")
    db.add_all([first, second])
    db.commit()

    with pytest.raises(FirebaseAuthError):
        find_or_link_firebase_user(db, claims(uid="same-uid", email="two@example.com"))

    duplicate = User(name="Case", email="TWO@EXAMPLE.COM")
    db.add(duplicate)
    db.commit()
    with pytest.raises(FirebaseAuthError):
        find_or_link_firebase_user(db, claims(uid="new", email="two@example.com"))


def test_firebase_token_is_accepted_before_legacy_jwt(monkeypatch, db):
    user = User(name="Firebase", email="person@example.com", firebase_uid="firebase-uid")
    db.add(user)
    db.commit()
    monkeypatch.setattr(
        "app.security.verify_firebase_token",
        lambda token: claims(uid="firebase-uid", email="person@example.com"),
    )

    current = get_current_user(
        HTTPAuthorizationCredentials(scheme="Bearer", credentials="firebase-token"), db
    )
    assert current.id == user.id


def test_legacy_jwt_remains_accepted_during_migration(db):
    user = User(name="Legacy", email="legacy@example.com", hashed_password=hash_password("password"))
    db.add(user)
    db.commit()
    token = create_access_token(user.id)

    current = get_current_user(
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db
    )
    assert current.id == user.id


def test_unlinkable_firebase_identity_does_not_fall_back_to_legacy_jwt(monkeypatch, db):
    linked = User(name="Linked", email="linked@example.com", firebase_uid="same-uid")
    legacy = User(
        name="Legacy", email="legacy@example.com", hashed_password=hash_password("password")
    )
    db.add_all([linked, legacy])
    db.commit()
    legacy_token = create_access_token(legacy.id)
    monkeypatch.setattr(
        "app.security.verify_firebase_token",
        lambda token: claims(uid="same-uid", email="legacy@example.com"),
    )

    with pytest.raises(HTTPException) as error:
        get_current_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=legacy_token), db
        )
    assert error.value.status_code == 401
    assert error.value.detail == "Firebase identity cannot be linked"
