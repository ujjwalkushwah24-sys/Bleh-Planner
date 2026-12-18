"""Prepare a private redacted trace export for local training."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from make_shards import build_shard_manifest


def load_export(path: str | Path) -> list[dict[str, Any]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return payload["records"]
    if isinstance(payload, list):
        return payload
    raise ValueError("trace export must be a JSON list or an object with records")


def prepare_export(source: str | Path, output_dir: str | Path, shard_size: int = 1000) -> dict[str, Any]:
    records = load_export(source)
    eligible = [
        record for record in records
        if record.get("eligible_for_training") is True
        and record.get("lifecycle_status") == "successful"
    ]
    return build_shard_manifest(eligible, output_dir, shard_size=shard_size)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare private verified traces for local training")
    parser.add_argument("source")
    parser.add_argument("output_dir")
    parser.add_argument("--shard-size", type=int, default=1000)
    args = parser.parse_args()
    print(json.dumps(prepare_export(args.source, args.output_dir, args.shard_size), indent=2))


if __name__ == "__main__":
    main()
