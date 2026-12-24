"""Server-side Firebase ID-token verification and strict identity linking."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import User


class FirebaseAuthError(ValueError):
    """A Firebase identity is invalid or cannot be linked safely."""


@dataclass(frozen=True)
class FirebaseClaims:
    uid: str
    email: str | None
    email_verified: bool
    project_id: str | None = None
    disabled: bool = False
    deleted: bool = False
    name: str | None = None


def _normalized_email(email: str | None) -> str:
    if not email or not email.strip():
        raise FirebaseAuthError("Firebase identity has no email")
    return email.strip().lower()


def verify_firebase_token(token: str) -> FirebaseClaims:
    """Verify a Firebase ID token using the Admin SDK and expected project."""
    if not token:
        raise FirebaseAuthError("Firebase token is missing")
    if not settings.firebase_auth_enabled or not settings.firebase_project_id:
        raise FirebaseAuthError("Firebase authentication is not configured")

    try:
        from firebase_admin import auth, credentials, get_app, initialize_app
        from firebase_admin.exceptions import FirebaseError
    except ImportError as exc:  # pragma: no cover - dependency is production-only
        raise FirebaseAuthError("Firebase Admin SDK is unavailable") from exc

    try:
        try:
            firebase_app = get_app()
        except ValueError:
            credential_json = getattr(settings, "firebase_credentials_json", None)
            if credential_json:
                firebase_app = initialize_app(
                    credentials.Certificate(json.loads(credential_json)),
                    {"projectId": settings.firebase_project_id},
                )
            else:
                firebase_app = initialize_app(options={"projectId": settings.firebase_project_id})
        decoded: dict[str, Any] = auth.verify_id_token(
            token,
            app=firebase_app,
            check_revoked=True,
        )
        if decoded.get("aud") != settings.firebase_project_id:
            raise FirebaseAuthError("Firebase token audience mismatch")
        uid = str(decoded.get("uid") or decoded.get("sub") or "")
        email = decoded.get("email")
        if not uid or not email or not decoded.get("email_verified", False):
            raise FirebaseAuthError("Firebase identity is not verified")
        record = auth.get_user(uid, app=firebase_app)
        if record.disabled:
            raise FirebaseAuthError("Firebase user is disabled")
        return FirebaseClaims(
            uid=uid,
            email=email,
            email_verified=True,
            project_id=str(decoded.get("aud")),
            disabled=bool(decoded.get("disabled", False)),
            deleted=bool(decoded.get("deleted", False)),
            name=decoded.get("name"),
        )
    except FirebaseAuthError:
        raise
    except Exception as exc:
        raise FirebaseAuthError("Firebase token verification failed") from exc


def find_or_link_firebase_user(db: Session, claims: FirebaseClaims) -> User:
    """Return the existing numeric user or create/link one without merging."""
    if not claims.uid or claims.disabled or claims.deleted or not claims.email_verified:
        raise FirebaseAuthError("Firebase identity is not eligible for linking")
    normalized_email = _normalized_email(claims.email)

    uid_users = db.scalars(select(User).where(User.firebase_uid == claims.uid)).all()
    email_users = db.scalars(
        select(User).where(func.lower(User.email) == normalized_email)
    ).all()
    if len(uid_users) > 1 or len(email_users) > 1:
        raise FirebaseAuthError("Firebase identity is ambiguous")

    uid_user = uid_users[0] if uid_users else None
    email_user = email_users[0] if email_users else None
    if uid_user is not None:
        if email_user is not None and email_user.id != uid_user.id:
            raise FirebaseAuthError("Firebase UID and email belong to different users")
        if _normalized_email(uid_user.email) != normalized_email:
            raise FirebaseAuthError("Firebase email does not match linked identity")
        return uid_user

    if email_user is not None:
        if email_user.firebase_uid and email_user.firebase_uid != claims.uid:
            raise FirebaseAuthError("Email is already linked to another Firebase user")
        email_user.firebase_uid = claims.uid
        email_user.firebase_linked_at = datetime.now(timezone.utc).replace(tzinfo=None)
        email_user.hashed_password = None
        db.flush()
        return email_user

    user = User(
        name=(claims.name or "Friend")[:120],
        email=normalized_email,
        firebase_uid=claims.uid,
        firebase_linked_at=datetime.now(timezone.utc).replace(tzinfo=None),
        hashed_password=None,
    )
    db.add(user)
    db.flush()
    return user
