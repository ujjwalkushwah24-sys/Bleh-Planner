"""Export a SQLAlchemy database to a portable, checksummed JSON manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime, time
from enum import Enum
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select

from app.db import Base
from app import models  # noqa: F401 - register all mapped tables


def _json_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


def _canonical_rows(rows: list[dict[str, Any]]) -> str:
    return json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def export_sqlite(output_path: str | Path, database_url: str = "sqlite:///./planner.db") -> dict[str, Any]:
    """Export all mapped tables without changing the source database."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url)
    tables: dict[str, Any] = {}

    with engine.connect() as connection:
        for table in Base.metadata.sorted_tables:
            columns = [column.name for column in table.columns]
            rows = [
                {column: _json_value(row._mapping[column]) for column in columns}
                for row in connection.execute(select(table)).fetchall()
            ]
            serialized = _canonical_rows(rows)
            tables[table.name] = {
                "columns": columns,
                "row_count": len(rows),
                "checksum": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
                "rows": rows,
            }

    manifest = {
        "format": "ai-planner-sqlite-export-v1",
        "schema_revision": "head",
        "exported_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "database_dialect": engine.dialect.name,
        "tables": tables,
    }
    output.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--database-url", default="sqlite:///./planner.db")
    args = parser.parse_args()
    export_sqlite(args.output, args.database_url)


if __name__ == "__main__":
    main()
