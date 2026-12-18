"""Import a checksummed export manifest into a SQLAlchemy database transaction."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, time
from enum import Enum
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import Session

from app.db import Base
from app import models  # noqa: F401 - register all mapped tables


def _table_map() -> dict[str, Any]:
    return {table.name: table for table in Base.metadata.sorted_tables}


def _decode_value(column: Any, value: Any) -> Any:
    if value is None:
        return None
    python_type = getattr(column.type, "python_type", None)
    if python_type is datetime:
        return datetime.fromisoformat(value)
    if python_type is date:
        return date.fromisoformat(value)
    if python_type is time:
        return time.fromisoformat(value)
    if isinstance(python_type, type) and issubclass(python_type, Enum):
        return python_type(value)
    return value


def _validate_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("format") != "ai-planner-sqlite-export-v1":
        raise ValueError("unsupported export manifest format")
    for table_name, payload in manifest.get("tables", {}).items():
        rows = payload.get("rows")
        if not isinstance(rows, list):
            raise ValueError(f"table {table_name} has no row list")
        if payload.get("row_count") != len(rows):
            raise ValueError(f"table {table_name} row count does not match manifest")


def _validate_foreign_keys(manifest: dict[str, Any]) -> None:
    table_map = _table_map()
    ids: dict[str, set[Any]] = {}
    for table_name, payload in manifest["tables"].items():
        table = table_map.get(table_name)
        if table is None:
            raise ValueError(f"unknown table {table_name}")
        primary_key = next(iter(table.primary_key.columns), None)
        if primary_key is not None:
            ids[table_name] = {row[primary_key.name] for row in payload["rows"]}
    for table_name, payload in manifest["tables"].items():
        table = table_map.get(table_name)
        if table is None:
            raise ValueError(f"unknown table {table_name}")
        for row in payload["rows"]:
            for foreign_key in table.foreign_keys:
                value = row.get(foreign_key.parent.name)
                if value is not None and value not in ids.get(foreign_key.column.table.name, set()):
                    raise ValueError(
                        f"foreign key {table_name}.{foreign_key.parent.name}={value} is missing"
                    )


def _reset_sequences(connection: Any) -> None:
    if connection.dialect.name != "postgresql":
        return
    for table in Base.metadata.sorted_tables:
        primary_key = next(iter(table.primary_key.columns), None)
        if primary_key is None:
            continue
        connection.execute(
            text(
                "SELECT setval(pg_get_serial_sequence(:table_name, :column_name), "
                "COALESCE((SELECT MAX(\"" + primary_key.name + "\") FROM \"" + table.name + "\"), 1), true)"
            ),
            {"table_name": table.name, "column_name": primary_key.name},
        )


def import_postgres(manifest_path: str | Path | dict[str, Any], database_url: str) -> dict[str, Any]:
    """Import a manifest in dependency order and commit only after validation."""
    if isinstance(manifest_path, dict):
        manifest = manifest_path
    else:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    _validate_manifest(manifest)
    _validate_foreign_keys(manifest)
    table_map = _table_map()
    engine = create_engine(database_url)
    inserted_rows = 0

    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            payload = manifest["tables"].get(table.name, {"rows": []})
            rows = payload["rows"]
            if not rows:
                continue
            column_names = {column.name for column in table.columns}
            values = [
                {
                    name: _decode_value(table.c[name], value)
                    for name, value in row.items()
                    if name in column_names
                }
                for row in rows
            ]
            connection.execute(table.insert(), values)
            inserted_rows += len(values)
        _reset_sequences(connection)

    return {"inserted_rows": inserted_rows, "tables": list(table_map)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args()
    print(import_postgres(args.manifest, args.database_url))


if __name__ == "__main__":
    main()
