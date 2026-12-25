#!/usr/bin/env python3
"""ContextOS M0: Read-only transcript structure inspector.

Reads a JSONL transcript file and prints ONLY structural statistics:
- Line count, file size, JSON parse success rate.
- Observed top-level keys, value types, and enum/role/step counts.
- Whether token-usage-like keys exist anywhere in the records.
Never prints raw user messages, assistant responses, or secret values.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


INTERESTING_HINT_KEYS = (
    "token",
    "usage",
    "model",
    "timestamp",
    "time",
    "created",
    "status",
    "error",
    "exit",
    "tool",
    "command",
    "file",
    "interrupt",
    "stop",
    "role",
    "type",
    "source",
    "truncated",
)


def collect_key_paths(obj: Any, prefix: str, out: set[str], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            out.add(path)
            collect_key_paths(v, path, out, depth + 1)
    elif isinstance(obj, list):
        for item in obj[:10]:
            collect_key_paths(item, f"{prefix}[]", out, depth + 1)


def inspect_transcript(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "path_suffix": path.suffix}

    total_lines = 0
    invalid_lines = 0
    top_keys: Counter[str] = Counter()
    key_types: dict[str, set[str]] = {}
    role_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    all_key_paths: set[str] = set()
    truncated_records = 0

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            total_lines += 1
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                invalid_lines += 1
                continue

            if not isinstance(rec, dict):
                continue

            for k, v in rec.items():
                top_keys[k] += 1
                key_types.setdefault(k, set()).add(type(v).__name__)

            if isinstance(rec.get("role"), str):
                role_counts[rec["role"]] += 1
            if isinstance(rec.get("type"), str):
                type_counts[rec["type"]] += 1
            if isinstance(rec.get("source"), str):
                source_counts[rec["source"]] += 1
            if rec.get("truncated_fields"):
                truncated_records += 1

            collect_key_paths(rec, "", all_key_paths)

    hint_matches = sorted(
        kp for kp in all_key_paths if any(h in kp.lower() for h in INTERESTING_HINT_KEYS)
    )

    return {
        "exists": True,
        "file_name": path.name,
        "size_bytes": path.stat().st_size,
        "total_lines": total_lines,
        "invalid_json_lines": invalid_lines,
        "top_level_key_counts": dict(top_keys.most_common()),
        "top_level_key_types": {k: sorted(v) for k, v in sorted(key_types.items())},
        "role_counts": dict(role_counts.most_common()),
        "type_counts": dict(type_counts.most_common()),
        "source_counts": dict(source_counts.most_common()),
        "truncated_field_records": truncated_records,
        "interesting_key_paths": hint_matches,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect JSONL transcript structure safely.")
    parser.add_argument("transcript_path", type=Path, help="Path to transcript.jsonl")
    args = parser.parse_args()
    summary = inspect_transcript(args.transcript_path)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
