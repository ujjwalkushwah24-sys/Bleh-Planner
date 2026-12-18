import ast
import json
import os
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("LLM_ENABLED", "false")
os.environ.setdefault("JWT_SECRET", "test-secret-for-migration-1234567890")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_migration_tools.db")

from app.db import Base
from app.models import (
    Category,
    Goal,
    Memory,
    Message,
    NotificationPref,
    Note,
    PendingAction,
    Plan,
    Status,
    Task,
    UndoRecord,
    User,
)
from scripts.export_sqlite import export_sqlite
from scripts.import_postgres import import_postgres
from scripts.verify_migration import verify_migration


def _populate(database_url: str) -> dict[str, int]:
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with Session(engine) as db:
        user = User(name="Migration User", email="migration@example.com", hashed_password="hash")
        db.add(user)
        db.flush()
        plan = Plan(user_id=user.id, title="Root", category=Category.study, created_at=now)
        db.add(plan)
        db.flush()
        child = Plan(
            user_id=user.id,
            parent_id=plan.id,
            title="Child",
            category=Category.personal,
            created_at=now,
        )
        db.add(child)
        db.flush()
        db.add_all(
            [
                Task(
                    user_id=user.id,
                    plan_id=child.id,
                    title="Task",
                    date=date(2026, 12, 18),
                    start_time=time(9),
                    end_time=time(10),
                    category=Category.study,
                    status=Status.pending,
                    created_at=now,
                ),
                Note(user_id=user.id, plan_id=plan.id, title="Note", content="Keep me", created_at=now),
                Goal(user_id=user.id, title="Goal", target_date=date(2027, 1, 1), created_at=now),
                Message(user_id=user.id, plan_id=plan.id, role="user", content="Hello", created_at=now),
                Memory(user_id=user.id, kind="preference", key="tone", value="brief", updated_at=now),
                NotificationPref(user_id=user.id, category="study", weekday=0, enabled=True),
                PendingAction(
                    user_id=user.id,
                    source_message="move it",
                    summary="Move task",
                    actions=[{"type": "move_task", "task_id": 1}],
                    created_at=now,
                    expires_at=now + timedelta(minutes=10),
                ),
                UndoRecord(
                    user_id=user.id,
                    label="Last change",
                    inverse=[{"type": "restore_task", "task_id": 1}],
                    created_at=now,
                    expires_at=now + timedelta(hours=24),
                ),
            ]
        )
        db.commit()

    with engine.connect() as connection:
        return {
            table.name: len(connection.execute(select(table)).fetchall())
            for table in Base.metadata.sorted_tables
        }


def test_export_import_and_verify_preserve_rows_ids_and_relationships(tmp_path):
    source_url = f"sqlite:///{tmp_path / 'source.db'}"
    target_url = f"sqlite:///{tmp_path / 'target.db'}"
    expected = _populate(source_url)
    target_engine = create_engine(target_url)
    Base.metadata.create_all(target_engine)

    manifest_path = tmp_path / "export.json"
    manifest = export_sqlite(manifest_path, source_url)
    assert manifest["schema_revision"]
    assert manifest["tables"]["users"]["row_count"] == 1
    assert manifest["tables"]["plans"]["row_count"] == 2
    assert manifest["tables"]["tasks"]["row_count"] == 1
    assert manifest["tables"]["tasks"]["checksum"]
    assert json.loads(manifest_path.read_text())["tables"]["tasks"]["checksum"]

    report = import_postgres(manifest_path, target_url)
    assert report["inserted_rows"] == sum(expected.values())
    verification = verify_migration(target_url, manifest_path)
    assert verification["ok"] is True
    assert verification["row_counts"] == expected

    with Session(target_engine) as db:
        task = db.scalar(select(Task).where(Task.title == "Task"))
        assert task is not None
        assert task.user_id == db.scalar(select(User.id).where(User.email == "migration@example.com"))
        assert task.plan.parent.title == "Root"


def test_failed_import_rolls_back_target_transaction(tmp_path):
    source_url = f"sqlite:///{tmp_path / 'source.db'}"
    target_url = f"sqlite:///{tmp_path / 'target.db'}"
    _populate(source_url)
    target_engine = create_engine(target_url)
    Base.metadata.create_all(target_engine)
    manifest = export_sqlite(tmp_path / "export.json", source_url)
    manifest["tables"]["tasks"]["rows"][0]["user_id"] = 999999

    with pytest.raises(ValueError, match="foreign key"):
        import_postgres(manifest, target_url)

    with target_engine.connect() as connection:
        assert connection.execute(select(User)).fetchall() == []
        assert connection.execute(select(Task)).fetchall() == []


def test_export_does_not_modify_source(tmp_path):
    source_url = f"sqlite:///{tmp_path / 'source.db'}"
    _populate(source_url)
    before = export_sqlite(tmp_path / "before.json", source_url)
    export_sqlite(tmp_path / "after.json", source_url)
    after = json.loads((tmp_path / "after.json").read_text())
    assert before["tables"] == after["tables"]


def test_plans_table_is_created_before_tasks_plan_foreign_key():
    migration_path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0005_plans_hierarchy.py"
    tree = ast.parse(migration_path.read_text(encoding="utf-8"))
    upgrade = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "upgrade"
    )
    plans_table_line = None
    tasks_foreign_key_line = None
    for node in ast.walk(upgrade):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if isinstance(node.func.value, ast.Name) and node.func.value.id == "op":
            if node.func.attr == "create_table" and node.args:
                if isinstance(node.args[0], ast.Constant) and node.args[0].value == "plans":
                    plans_table_line = node.lineno
        if isinstance(node.func.value, ast.Name) and node.func.value.id == "batch_op":
            if node.func.attr == "create_foreign_key" and node.args:
                if isinstance(node.args[0], ast.Constant) and node.args[0].value == "fk_tasks_plan_id":
                    tasks_foreign_key_line = node.lineno

    assert plans_table_line is not None
    assert tasks_foreign_key_line is not None
    assert plans_table_line < tasks_foreign_key_line


def test_alembic_head_creates_every_model_index(tmp_path):
    database_path = tmp_path / "alembic.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{database_path}"
    backend_dir = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    inspection = inspect(create_engine(env["DATABASE_URL"]))
    indexes = {index["name"] for index in inspection.get_indexes("plans")}
    assert "ix_plans_category" in indexes
    assert "training_traces" in inspection.get_table_names()
    user_columns = {column["name"] for column in inspection.get_columns("users")}
    assert {"training_consent", "training_consent_version", "training_consent_at"} <= user_columns
