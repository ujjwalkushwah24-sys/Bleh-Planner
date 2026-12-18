"""Create deterministic chronological training shards with replay metadata."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def _timestamp(record: dict[str, Any]) -> str:
    return str(record.get("created_at") or record.get("timestamp") or "")


_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_BLOCKED_KEYS = {"user_id", "email", "name", "display_name", "device_id", "user_placeholder"}


def _safe_value(value: Any, key: str | None = None) -> Any:
    if key and key.lower() in _BLOCKED_KEYS:
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): _safe_value(v, str(k)) for k, v in value.items() if str(k).lower() not in _BLOCKED_KEYS}
    if isinstance(value, list):
        return [_safe_value(item, key) for item in value]
    if isinstance(value, str):
        return _EMAIL_RE.sub("[EMAIL]", value)
    return value


def _safe_record(record: dict[str, Any]) -> dict[str, Any]:
    """Keep only redacted export fields; reject identity data at every depth."""
    return _safe_value(record)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_shard_manifest(
    records: list[dict[str, Any]],
    output_dir: str | Path,
    *,
    shard_size: int = 1000,
    replay_count: int = 32,
) -> dict[str, Any]:
    """Write stable JSON shards and return a checksum-bearing manifest."""
    if shard_size < 1 or replay_count < 0:
        raise ValueError("shard_size must be positive and replay_count cannot be negative")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    safe = sorted((_safe_record(record) for record in records), key=_timestamp)
    serialized_dataset = json.dumps(safe, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    dataset_sha256 = _sha256(serialized_dataset)
    n = len(safe)
    if n >= 3:
        train_end = max(1, min(n - 2, int(n * 0.8)))
        validation_end = max(train_end + 1, min(n - 1, int(n * 0.9)))
    else:
        train_end = max(1, int(n * 0.8)) if n else 0
        validation_end = max(train_end, int(n * 0.9)) if n else 0
    boundaries = {
        "train_end": _timestamp(safe[train_end - 1]) if train_end else "",
        "validation_end": _timestamp(safe[validation_end - 1]) if validation_end else "",
        "test_end": _timestamp(safe[-1]) if n else "",
    }
    shards: list[dict[str, Any]] = []
    for index, start in enumerate(range(0, n, shard_size)):
        chunk = safe[start:start + shard_size]
        replay = safe[max(0, start - replay_count):start] if start else []
        payload = {"records": chunk, "replay": replay}
        data = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2).encode()
        path = output / f"shard-{index:05d}.json"
        path.write_bytes(data)
        shards.append({
            "index": index,
            "path": path.name,
            "start": start,
            "count": len(chunk),
            "replay_count": len(replay),
            "first_timestamp": _timestamp(chunk[0]) if chunk else "",
            "last_timestamp": _timestamp(chunk[-1]) if chunk else "",
            "sha256": _sha256(data),
        })
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "record_count": n,
        "directory": str(output.resolve()),
        "dataset_sha256": dataset_sha256,
        "split_boundaries": boundaries,
        "shards": shards,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
    )
    return manifest
