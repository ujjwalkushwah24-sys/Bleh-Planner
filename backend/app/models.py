import enum
from datetime import datetime, date, time, timezone

from sqlalchemy import String, Text, Boolean, DateTime, Date, Time, ForeignKey, Enum, Float, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Status(str, enum.Enum):
    pending = "pending"
    completed = "completed"
    partial = "partial"
    skipped = "skipped"


class Category(str, enum.Enum):
    study = "study"
    workout = "workout"
    diet = "diet"
    work = "work"
    personal = "personal"
    todo = "todo"
    other = "other"


class PlanKind(str, enum.Enum):
    plan = "plan"
    schedule = "schedule"


class TaskKind(str, enum.Enum):
    task = "task"
    todo = "todo"


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="Friend")
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    firebase_uid: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True, index=True)
    firebase_linked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    training_consent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    training_consent_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    training_consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alarm_ringtone: Mapped[str] = mapped_column(String(255), default="default")
    notification_ringtone: Mapped[str] = mapped_column(String(255), default="default")
    theme: Mapped[str] = mapped_column(String(40), default="system")
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    tasks: Mapped[list["Task"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    plans: Mapped[list["Plan"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    notes: Mapped[list["Note"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    goals: Mapped[list["Goal"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    messages: Mapped[list["Message"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    memories: Mapped[list["Memory"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    notification_prefs: Mapped[list["NotificationPref"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    pending_actions: Mapped[list["PendingAction"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    undo_records: Mapped[list["UndoRecord"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    training_traces: Mapped[list["TrainingTrace"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class TrainingTrace(Base):
    """Private, consent-gated record of one teacher/planner lifecycle."""
    __tablename__ = "training_traces"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    request_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    proposal_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    outcome_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    provider: Mapped[str] = mapped_column(String(40), default="unknown")
    model: Mapped[str] = mapped_column(String(120), default="unknown")
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    lifecycle_status: Mapped[str] = mapped_column(String(40), index=True)
    eligible_for_training: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    consent_version: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)

    user: Mapped[User] = relationship(back_populates="training_traces")


class Plan(Base):
    """Recursive container node: a plan contains plans, tasks and notes.

    ``parent_id`` is self-referential with no fixed depth limit; the service
    layer rejects cycles and cross-user parents. Alert fields are nullable
    overrides: NULL means "inherit from parent plan, else user global".
    """
    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    objective: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[Category] = mapped_column(Enum(Category), default=Category.other, index=True)
    kind: Mapped[PlanKind] = mapped_column(Enum(PlanKind), default=PlanKind.plan, index=True)
    sort_order: Mapped[int] = mapped_column(default=0)
    # Optional schedule for the plan itself (drives a plan-level reminder).
    scheduled_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    # Alert overrides (NULL = inherit). Notification and alarm are separate.
    notification_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notification_minutes_before: Mapped[int | None] = mapped_column(nullable=True)
    notification_ringtone: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alarm_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    alarm_minutes_before: Mapped[int | None] = mapped_column(nullable=True)
    alarm_ringtone: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    user: Mapped[User] = relationship(back_populates="plans")
    parent: Mapped["Plan | None"] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list["Plan"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan", order_by="Plan.sort_order")
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="Task.date, Task.start_time")
    notes: Mapped[list["Note"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="Note.sort_order")


class Note(Base):
    """Free-text node inside a plan (or a standalone user note)."""
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    user: Mapped[User] = relationship(back_populates="notes")
    plan: Mapped[Plan | None] = relationship(back_populates="notes")


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"), index=True, nullable=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    start_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    end_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    category: Mapped[Category] = mapped_column(Enum(Category), default=Category.other, index=True)
    kind: Mapped[TaskKind] = mapped_column(Enum(TaskKind), default=TaskKind.task, index=True)
    status: Mapped[Status] = mapped_column(Enum(Status), default=Status.pending)
    sort_order: Mapped[int] = mapped_column(default=0)
    actual_minutes: Mapped[float] = mapped_column(Float, default=0)  # device-reported effort
    # Nullable alert overrides: NULL = inherit (parent plan, then user global
    # for tones / defaults for flags). Existing rows were backfilled so
    # their effective behaviour is unchanged.
    # No column-level Python defaults: explicit None must persist as NULL
    # (= inherit); a default here would silently turn "unset" into True/0.
    alarm_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    alarm_minutes_before: Mapped[int | None] = mapped_column(nullable=True)
    alarm_ringtone: Mapped[str | None] = mapped_column(String(255), nullable=True)  # None/"" = inherit
    notification_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notification_minutes_before: Mapped[int | None] = mapped_column(nullable=True)
    notification_ringtone: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recurring: Mapped[str] = mapped_column(String(40), default="none")  # none/daily/weekly/monthly; weekday csv for weekly
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    user: Mapped[User] = relationship(back_populates="tasks")
    plan: Mapped[Plan | None] = relationship(back_populates="tasks")


class Goal(Base):
    __tablename__ = "goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    user: Mapped[User] = relationship(back_populates="goals")


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id"), index=True, nullable=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant | system
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    user: Mapped[User] = relationship(back_populates="messages")


class Memory(Base):
    """Long-term facts the AI learned. kind: goal|study|workout|diet|preference|event|progress"""
    __tablename__ = "memories"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    key: Mapped[str] = mapped_column(String(255))        # e.g. "python_topic"
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    user: Mapped[User] = relationship(back_populates="memories")


class NotificationPref(Base):
    """Per-category/weekday notification rule, e.g. workout off on Sundays (weekday 6)."""
    __tablename__ = "notification_prefs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)  # Category value or "all"
    weekday: Mapped[int | None] = mapped_column(nullable=True)    # 0=Mon..6=Sun, None=every day
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    user: Mapped[User] = relationship(back_populates="notification_prefs")


class PendingAction(Base):
    """LLM-proposed mutations awaiting explicit user confirmation.

    The raw proposed actions are stored JSON, but ownership and expiry are
    enforced by the backend before any of them can execute. This prevents a
    hallucinated or prompt-injected plan from changing data merely because
    the model emitted it.
    """
    __tablename__ = "pending_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    source_message: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    actions: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)

    user: Mapped[User] = relationship(back_populates="pending_actions")


class UndoRecord(Base):
    """Inverse operations for one executed chat turn.

    Snapshots are deliberately stored per affected record rather than as a
    text instruction, so the backend—not the LLM—decides how an undo is
    applied and can verify ownership before reversing it.
    """
    __tablename__ = "undo_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    label: Mapped[str] = mapped_column(String(255), default="Last change")
    inverse: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)

    user: Mapped[User] = relationship(back_populates="undo_records")
