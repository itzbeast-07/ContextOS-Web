#!/usr/bin/env python3
"""ContextOS M0: Minimal read-only, fail-open Antigravity hook inspector.

Design goals:
- Zero third-party dependencies (Python 3.12 standard library only).
- Read-only: never modifies tool output, never blocks or rewrites commands.
- Fail-open: any error silently falls back to printing "{}" and exiting 0.
- Privacy-first: by default records ONLY field names, data types, lengths,
  and a small allowlist of non-sensitive diagnostic metadata (e.g., tool name,
  whether a transcript path exists on disk). Never logs raw tool output,
  raw command strings, file contents, or secrets.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Project-local log directory (excluded from Git via .gitignore).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
LOG_FILE = LOG_DIR / "hook_events.jsonl"

# Conservative allowlist of scalar field names whose short values are safe to
# record for M0 structural verification (never tool output, args, or secrets).
SAFE_SCALAR_KEYS = {
    "toolName",
    "tool_name",
    "event",
    "hookEventName",
    "hook_event_name",
    "status",
    "exitCode",
    "exit_code",
    "model",
    "modelName",
    "model_name",
    "workspace",
    "workspacePath",
    "workspace_path",
    "cwd",
}

# Heuristic secret detector so even unexpected key names can't leak tokens.
SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|"
    r"Bearer\s+[A-Za-z0-9._-]{12,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+KEY-----)",
    re.IGNORECASE,
)

MAX_DEPTH = 6
MAX_LIST_ITEMS = 20
MAX_SAFE_STR_LEN = 120


def _short_hash(value: str) -> str:
    """Return a short non-reversible SHA-256 prefix for correlation."""
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:12]


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(
        token in lowered
        for token in ("token", "secret", "password", "passwd", "key", "auth", "cookie", "credential")
    )


def summarize_schema(obj: Any, key_name: str = "", depth: int = 0) -> Any:
    """Recursively convert an arbitrary JSON value into a sanitized schema summary.

    Records field names, JSON types, lengths, and safe diagnostic booleans.
    Does NOT persist raw file contents, command text, or tool output text.
    """
    if depth > MAX_DEPTH:
        return {"type": type(obj).__name__, "truncated_depth": True}

    if obj is None:
        return {"type": "null"}

    if isinstance(obj, bool):
        return {"type": "bool", "value": obj}

    if isinstance(obj, (int, float)):
        entry: dict[str, Any] = {"type": type(obj).__name__}
        if key_name in SAFE_SCALAR_KEYS and not _is_sensitive_key(key_name):
            entry["value"] = obj
        return entry

    if isinstance(obj, str):
        entry = {
            "type": "str",
            "len_chars": len(obj),
            "len_lines": obj.count("\n") + (1 if obj else 0),
        }
        if SECRET_PATTERN.search(obj):
            entry["redacted"] = True
            return entry

        lowered = key_name.lower()
        if "conversation" in lowered and "id" in lowered:
            entry["id_hash"] = _short_hash(obj)
        elif "transcript" in lowered and "path" in lowered:
            try:
                p = Path(obj)
                entry["exists"] = p.exists()
                entry["suffix"] = p.suffix
                entry["size_bytes"] = p.stat().st_size if p.exists() else None
            except OSError:
                entry["exists"] = False
        elif key_name in SAFE_SCALAR_KEYS and not _is_sensitive_key(key_name):
            entry["value"] = obj[:MAX_SAFE_STR_LEN]
        return entry

    if isinstance(obj, list):
        return {
            "type": "list",
            "len": len(obj),
            "items_sample": [
                summarize_schema(item, key_name="", depth=depth + 1)
                for item in obj[:MAX_LIST_ITEMS]
            ],
        }

    if isinstance(obj, dict):
        return {
            "type": "dict",
            "len": len(obj),
            "keys": {
                str(k): summarize_schema(v, key_name=str(k), depth=depth + 1)
                for k, v in obj.items()
            },
        }

    return {"type": type(obj).__name__}


def inspect_stdin_payload(raw_stdin: str) -> dict[str, Any]:
    """Build a sanitized diagnostic record from raw stdin JSON."""
    now_utc = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "captured_at_utc": now_utc,
        "inspector_version": "m0-0.1.0",
        "stdin_len_bytes": len(raw_stdin.encode("utf-8", errors="replace")),
        "process_cwd": os.getcwd(),
        "platform": sys.platform,
    }

    if not raw_stdin.strip():
        record["parse_status"] = "empty_stdin"
        return record

    try:
        payload = json.loads(raw_stdin)
    except json.JSONDecodeError as exc:
        record["parse_status"] = "invalid_json"
        record["error_type"] = type(exc).__name__
        return record

    record["parse_status"] = "ok"
    if isinstance(payload, dict):
        record["top_level_keys"] = sorted(str(k) for k in payload.keys())
    record["schema"] = summarize_schema(payload)
    return record


def append_log(record: dict[str, Any], log_path: Path = LOG_FILE) -> None:
    """Append one sanitized JSON line to the local diagnostic log."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> int:
    """Read stdin, log sanitized schema metadata, emit no-op JSON, fail open."""
    try:
        raw_stdin = sys.stdin.read()
        record = inspect_stdin_payload(raw_stdin)
        append_log(record)
    except Exception:
        # Fail-open contract: never break or stall the host coding agent.
        pass

    # Always return an empty JSON object (no-op: do not modify or block anything).
    sys.stdout.write("{}\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
