"""Verify a target database against an exported manifest before cutover."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime, time
from enum import Enum
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select, text

from app.db import Base
from app import models  # noqa: F401 - register all mapped tables


def _json_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


def _rows(connection: Any, table: Any) -> list[dict[str, Any]]:
    columns = [column.name for column in table.columns]
    return [
        {column: _json_value(row._mapping[column]) for column in columns}
        for row in connection.execute(select(table)).fetchall()
    ]


def _checksum(rows: list[dict[str, Any]]) -> str:
    serialized = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _alembic_revision(connection: Any) -> str | None:
    if not connection.dialect.has_table(connection, "alembic_version"):
        return None
    return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()


def verify_migration(database_url: str, manifest_path: str | Path) -> dict[str, Any]:
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    engine = create_engine(database_url)
    row_counts: dict[str, int] = {}
    mismatches: list[str] = []
    with engine.connect() as connection:
        for table in Base.metadata.sorted_tables:
            expected = manifest["tables"].get(table.name, {"row_count": 0, "checksum": None})
            actual_rows = _rows(connection, table)
            row_counts[table.name] = len(actual_rows)
            if len(actual_rows) != expected["row_count"]:
                mismatches.append(f"{table.name}: row count differs")
            if expected.get("checksum") and _checksum(actual_rows) != expected["checksum"]:
                mismatches.append(f"{table.name}: checksum differs")
        revision = _alembic_revision(connection)

    return {
        "ok": not mismatches,
        "row_counts": row_counts,
        "mismatches": mismatches,
        "alembic_revision": revision,
        "expected_schema_revision": manifest.get("schema_revision"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args()
    report = verify_migration(args.database_url, args.manifest)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
