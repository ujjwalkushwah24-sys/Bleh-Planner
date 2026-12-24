import re
from datetime import date as date_t, time as time_t

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .models import Category, Plan, Status, Task

#: The six per-item alert override fields. NULL/absent = inherit.
ALERT_FIELDS = (
    "notification_enabled", "notification_minutes_before", "notification_ringtone",
    "alarm_enabled", "alarm_minutes_before", "alarm_ringtone",
)

_HTML_TAG = re.compile(r"<[^>]{0,200}>")


def _clean_text(v: str) -> str:
    """Strip anything that looks like an HTML/script tag; keep plain text untouched.

    The Android app renders text natively (no XSS sink today), but stored
    markup in titles/descriptions is still rejected at the boundary so a
    future web client can never inherit a stored-XSS payload.
    """
    return _HTML_TAG.sub("", v).strip()


class UserCreate(BaseModel):
    name: str = Field(default="Friend", min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserOut"


class NotificationPrefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    category: str
    weekday: int | None
    enabled: bool


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    alarm_ringtone: str
    notification_ringtone: str
    theme: str
    notifications_enabled: bool
    notification_prefs: list[NotificationPrefOut] = []


class TrainingConsentIn(BaseModel):
    enabled: bool


class TrainingConsentOut(BaseModel):
    enabled: bool
    version: str | None = None
    consented_at: str | None = None


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    alarm_ringtone: str | None = Field(default=None, max_length=255)
    notification_ringtone: str | None = Field(default=None, max_length=255)
    theme: str | None = Field(default=None, max_length=40)
    notifications_enabled: bool | None = None

    @field_validator("name", "alarm_ringtone", "notification_ringtone", "theme", mode="after")
    @classmethod
    def _strip_markup(cls, v):
        return _clean_text(v) if isinstance(v, str) else v


class AlertOverrideMixin(BaseModel):
    """Nullable per-item alert overrides; None = inherit (parent plan, then
    user global). Clients omit a field to inherit, or send null in an update
    to reset an override back to inherited."""

    notification_enabled: bool | None = None
    notification_minutes_before: int | None = Field(default=None, ge=0, le=1440)
    notification_ringtone: str | None = Field(default=None, max_length=255)
    alarm_enabled: bool | None = None
    alarm_minutes_before: int | None = Field(default=None, ge=0, le=1440)
    alarm_ringtone: str | None = Field(default=None, max_length=255)

    @field_validator(
        "notification_ringtone", "alarm_ringtone", mode="after"
    )
    @classmethod
    def _strip_tone_markup(cls, v):
        return _clean_text(v) if isinstance(v, str) else v


class TaskCreate(AlertOverrideMixin):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=5000)
    date: date_t
    start_time: time_t
    end_time: time_t
    category: Category = Category.other
    plan_id: int | None = None
    recurring: str = "none"

    @field_validator("title", "description", mode="after")
    @classmethod
    def _strip_markup(cls, v: str) -> str:
        return _clean_text(v)

    @field_validator("recurring", mode="after")
    @classmethod
    def _recurring_shape(cls, v: str) -> str:
        if v in ("none", "daily", "weekly", "monthly") or re.fullmatch(r"weekdays:(\d,?)+", v or ""):
            return v
        raise ValueError("recurring must be none|daily|weekly|monthly|weekdays:<0-6,...>")

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class TaskUpdate(AlertOverrideMixin):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    date: date_t | None = None
    start_time: time_t | None = None
    end_time: time_t | None = None
    category: Category | None = None
    status: Status | None = None
    actual_minutes: float | None = Field(default=None, ge=0, le=1440)
    plan_id: int | None = None
    recurring: str | None = None

    @field_validator("title", "description", mode="after")
    @classmethod
    def _strip_markup(cls, v):
        return _clean_text(v) if isinstance(v, str) else v

    @model_validator(mode="after")
    def _end_after_start(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class TaskOut(BaseModel):
    """Raw override fields (nullable; None = inherit) plus server-resolved
    effective_* values the client schedules from."""

    id: int
    user_id: int
    plan_id: int | None = None
    title: str
    description: str
    date: date_t
    start_time: time_t
    end_time: time_t
    category: Category
    status: Status
    actual_minutes: float
    # raw overrides
    alarm_enabled: bool | None = None
    alarm_minutes_before: int | None = None
    alarm_ringtone: str | None = None
    notification_enabled: bool | None = None
    notification_minutes_before: int | None = None
    notification_ringtone: str | None = None
    # effective (resolved: task -> parent plans -> user global)
    effective_alarm_enabled: bool = True
    effective_alarm_minutes_before: int = 0
    effective_alarm_ringtone: str = "default"
    effective_notification_enabled: bool = True
    effective_notification_minutes_before: int = 0
    effective_notification_ringtone: str = "default"
    alert_customized: bool = False
    recurring: str


class PlanCreate(AlertOverrideMixin):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=5000)
    objective: str = Field(default="", max_length=5000)
    category: Category = Category.other
    parent_id: int | None = None
    scheduled_date: date_t | None = None
    start_time: time_t | None = None
    sort_order: int = 0

    @field_validator("title", "description", "objective", mode="after")
    @classmethod
    def _strip_markup(cls, v: str) -> str:
        return _clean_text(v)


class PlanUpdate(AlertOverrideMixin):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    objective: str | None = Field(default=None, max_length=5000)
    category: Category | None = None
    parent_id: int | None = None
    scheduled_date: date_t | None = None
    start_time: time_t | None = None
    sort_order: int | None = None

    @field_validator("title", "description", "objective", mode="after")
    @classmethod
    def _strip_markup(cls, v):
        return _clean_text(v) if isinstance(v, str) else v


class PlanOut(BaseModel):
    id: int
    user_id: int
    parent_id: int | None = None
    title: str
    description: str
    objective: str
    category: Category
    sort_order: int
    scheduled_date: date_t | None = None
    start_time: time_t | None = None
    # raw overrides
    notification_enabled: bool | None = None
    notification_minutes_before: int | None = None
    notification_ringtone: str | None = None
    alarm_enabled: bool | None = None
    alarm_minutes_before: int | None = None
    alarm_ringtone: str | None = None
    # effective (resolved against ancestors + user global)
    effective_notification_enabled: bool = True
    effective_notification_minutes_before: int = 0
    effective_notification_ringtone: str = "default"
    effective_alarm_enabled: bool = True
    effective_alarm_minutes_before: int = 0
    effective_alarm_ringtone: str = "default"
    alert_customized: bool = False
    # rollups + navigation
    completed_count: int = 0
    total_count: int = 0
    progress_percent: float = 0.0
    child_plan_count: int = 0
    task_count: int = 0
    note_count: int = 0
    children: list[dict] = []
    breadcrumbs: list[dict] = []


class NoteCreate(BaseModel):
    plan_id: int | None = None
    title: str = Field(default="", max_length=255)
    content: str = Field(default="", max_length=10000)
    sort_order: int = 0

    @field_validator("title", "content", mode="after")
    @classmethod
    def _strip_markup(cls, v: str) -> str:
        return _clean_text(v)


class NoteUpdate(BaseModel):
    plan_id: int | None = None
    title: str | None = Field(default=None, max_length=255)
    content: str | None = Field(default=None, max_length=10000)
    sort_order: int | None = None

    @field_validator("title", "content", mode="after")
    @classmethod
    def _strip_markup(cls, v):
        return _clean_text(v) if isinstance(v, str) else v


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    plan_id: int | None = None
    title: str
    content: str
    sort_order: int


def _tone_set(v) -> bool:
    return v is not None and v != ""


def _resolve_alerts(chain, user) -> dict:
    """First non-None wins walking: item -> parent plans (nearest first) ->
    user global / defaults. `chain` is a list of objects exposing the six
    alert fields (tones: None/"" = unset)."""
    eff: dict = {}
    for f in ("notification_enabled", "notification_minutes_before",
              "alarm_enabled", "alarm_minutes_before"):
        eff[f] = next((getattr(o, f) for o in chain if getattr(o, f) is not None), None)
        if eff[f] is None:
            eff[f] = True if f.endswith("_enabled") else 0
    for f, global_tone in (("notification_ringtone", user.notification_ringtone),
                           ("alarm_ringtone", user.alarm_ringtone)):
        eff[f] = next((getattr(o, f) for o in chain if _tone_set(getattr(o, f))), None) or global_tone or "default"
    return eff


def _alert_customized(obj) -> bool:
    return any(
        (getattr(obj, f) is not None and getattr(obj, f) != "")
        for f in ALERT_FIELDS
    )


def _ancestors(db, plan: Plan) -> list[Plan]:
    out, seen, cur = [], {plan.id}, plan.parent
    while cur is not None and cur.id not in seen:
        out.append(cur)
        seen.add(cur.id)
        cur = cur.parent
    return out


def task_out(db, task: Task, user) -> dict:
    """Task dict with raw overrides + effective alerts resolved server-side."""
    chain = [task]
    if task.plan_id:
        plan = db.get(Plan, task.plan_id)
        if plan is not None and plan.user_id == task.user_id:
            chain.append(plan)
            chain.extend(_ancestors(db, plan))
    eff = _resolve_alerts(chain, user)
    return {
        "id": task.id, "user_id": task.user_id, "plan_id": task.plan_id,
        "title": task.title, "description": task.description or "",
        "date": task.date, "start_time": task.start_time, "end_time": task.end_time,
        "category": task.category, "status": task.status,
        "actual_minutes": task.actual_minutes,
        "alarm_enabled": task.alarm_enabled,
        "alarm_minutes_before": task.alarm_minutes_before,
        "alarm_ringtone": task.alarm_ringtone,
        "notification_enabled": task.notification_enabled,
        "notification_minutes_before": task.notification_minutes_before,
        "notification_ringtone": task.notification_ringtone,
        "effective_alarm_enabled": eff["alarm_enabled"],
        "effective_alarm_minutes_before": eff["alarm_minutes_before"],
        "effective_alarm_ringtone": eff["alarm_ringtone"],
        "effective_notification_enabled": eff["notification_enabled"],
        "effective_notification_minutes_before": eff["notification_minutes_before"],
        "effective_notification_ringtone": eff["notification_ringtone"],
        "alert_customized": _alert_customized(task),
        "recurring": task.recurring or "none",
    }


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=5000)
    target_date: date_t | None = None

    @field_validator("title", "description", mode="after")
    @classmethod
    def _strip_markup(cls, v: str) -> str:
        return _clean_text(v)


class GoalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    title: str
    description: str
    target_date: date_t | None
    active: bool


class CheckInAckRequest(BaseModel):
    # Sent by the client only after the check-in notification posted.
    task_id: int
    date: date_t

class CheckInRespondRequest(BaseModel):
    task_id: int
    date: date_t
    status: Status


class ChatRequest(BaseModel):
    # Kept optional during migration from the demo client. Authenticated
    # requests always use the JWT user and ignore/reject a mismatched id.
    user_id: int | None = None
    # When set, the chat is contextual to this plan (must belong to the user).
    plan_id: int | None = None
    message: str = Field(min_length=1, max_length=4000)


class ChatResponse(BaseModel):
    status: str = "ok"  # ok | executed | confirmation_required | cancelled | undone | not_found | ...
    reply: str
    actions: list[dict] = []  # what the backend actually did, for transparency/UI refresh
    pending_id: int | None = None  # set when confirmation is required
    pending_summary: list[str] = []  # backend-authored, exact proposed effects
    undo_id: int | None = None  # set when the executed turn can be undone
    warnings: list[str] = []  # rejected/ambiguous proposals, never executed


class DashboardOut(BaseModel):
    daily: list[dict]
    weekly: list[dict]
    monthly: list[dict]
    completion_percent: float
    category_breakdown: dict
    insights: list[str]
    ai_summary: str
    # The anchor (last day) the windows end at; echoes the request so the
    # client can page through history. Defaults to response date.
    anchor: date_t | None = None


def _child_summary(db, plan, user, progress) -> dict:
    """One-level child summary. Carries the schedule + resolved effective
    alerts so clients (alarm resync) can arm nested plan reminders without
    an extra fetch per child."""
    eff = _resolve_alerts([plan] + _ancestors(db, plan), user)
    return {
        "id": plan.id, "title": plan.title, "category": plan.category,
        "scheduled_date": plan.scheduled_date, "start_time": plan.start_time,
        "effective_notification_enabled": eff["notification_enabled"],
        "effective_notification_minutes_before": eff["notification_minutes_before"],
        "effective_notification_ringtone": eff["notification_ringtone"],
        "effective_alarm_enabled": eff["alarm_enabled"],
        "effective_alarm_minutes_before": eff["alarm_minutes_before"],
        "effective_alarm_ringtone": eff["alarm_ringtone"],
        "completed_count": progress.get(plan.id, (0, 0))[0] if progress else 0,
        "total_count": progress.get(plan.id, (0, 0))[1] if progress else 0,
    }


def plan_out(db, plan: Plan, user, *, progress: dict | None = None, breadcrumbs: list[dict] | None = None) -> dict:
    """Plan dict with effective alerts, rollup counts and breadcrumbs.
    `progress` maps plan_id -> (completed, total) precomputed by the service
    (single O(n) pass) so serialization stays cheap."""
    chain = [plan] + _ancestors(db, plan)
    eff = _resolve_alerts(chain, user)
    done, total = (0, 0)
    if progress is not None:
        done, total = progress.get(plan.id, (0, 0))
    return {
        "id": plan.id, "user_id": plan.user_id, "parent_id": plan.parent_id,
        "title": plan.title, "description": plan.description or "",
        "objective": plan.objective or "", "category": plan.category,
        "sort_order": plan.sort_order,
        "scheduled_date": plan.scheduled_date, "start_time": plan.start_time,
        "notification_enabled": plan.notification_enabled,
        "notification_minutes_before": plan.notification_minutes_before,
        "notification_ringtone": plan.notification_ringtone,
        "alarm_enabled": plan.alarm_enabled,
        "alarm_minutes_before": plan.alarm_minutes_before,
        "alarm_ringtone": plan.alarm_ringtone,
        "effective_notification_enabled": eff["notification_enabled"],
        "effective_notification_minutes_before": eff["notification_minutes_before"],
        "effective_notification_ringtone": eff["notification_ringtone"],
        "effective_alarm_enabled": eff["alarm_enabled"],
        "effective_alarm_minutes_before": eff["alarm_minutes_before"],
        "effective_alarm_ringtone": eff["alarm_ringtone"],
        "alert_customized": _alert_customized(plan),
        "completed_count": done, "total_count": total,
        "progress_percent": round(done / total * 100, 1) if total else 0.0,
        "child_plan_count": len(plan.children),
        "task_count": len(plan.tasks),
        "note_count": len(plan.notes),
        "children": [
            _child_summary(db, ch, user, progress)
            for ch in plan.children
        ],
        "breadcrumbs": breadcrumbs or [],
    }
