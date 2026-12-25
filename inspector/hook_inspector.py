#!/usr/bin/env python3
"""ContextOS M1.0: Read-only, fail-open Antigravity hook inspector.

Design goals:
- Zero third-party dependencies (Python 3.12 standard library only).
- Runs directly with plain Python (no package installation or venv required).
- Read-only: never modifies tool output, never blocks or rewrites commands.
- Fail-open: any error silently falls back to printing "{}" and exiting 0.
- Strict path-aware allowlist: extracts ONLY explicitly approved metadata paths.
  Arbitrary nested JSON keys, unknown top-level key names, raw tool output,
  raw command strings, user prompts, file contents, and machine-specific paths
  are never persisted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NoReturn

INSPECTOR_VERSION = "m1.0-0.2.1"

# Project-local default log file (ignored by Git via .gitignore).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOG_FILE = PROJECT_ROOT / "logs" / "hook_events.jsonl"
LOG_PATH_ENV_VAR = "CONTEXTOS_HOOK_LOG_PATH"

# Exact approved top-level payload keys observed on live Antigravity PostToolUse
# events. Unknown top-level keys are counted, never recorded by name or value.
KNOWN_TOP_LEVEL_KEYS = frozenset(
    {
        "artifactDirectoryPath",
        "conversationId",
        "cwd",
        "error",
        "hookEventName",
        "lastUserInput",
        "modelName",
        "result",
        "rootConversationId",
        "stepIdx",
        "toolCall",
        "transcriptPath",
        "workspacePaths",
    }
)

# Closed allowlist of recognized hook event names (PostToolUse verified live;
# remaining entries are standard lifecycle event names).
ALLOWED_HOOK_EVENT_NAMES = frozenset(
    {
        "PreToolUse",
        "PostToolUse",
        "PostToolUseFailure",
        "UserPromptSubmit",
        "SessionStart",
        "SessionEnd",
        "Stop",
        "SubagentStart",
        "SubagentStop",
        "PreCompact",
        "Notification",
    }
)

# Known transcript filenames and suffixes safe to record without leaking local names.
KNOWN_TRANSCRIPT_FILENAMES = frozenset({"transcript.jsonl", "transcript_full.jsonl"})
ALLOWED_TRANSCRIPT_SUFFIXES = frozenset({".jsonl"})

# Strict single-token identifier patterns (reject paths, '=', '@', whitespace, newlines).
MODEL_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
TOOL_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,79}")

# Heuristic secret detector for length/redaction checks on text fields.
SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|"
    r"Bearer\s+[A-Za-z0-9._-]{12,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+KEY-----)",
    re.IGNORECASE,
)

MAX_SAFE_STR_LEN = 80


class _ArgumentParseError(Exception):
    """Raised on malformed CLI arguments so main() fails open without BaseException."""


class _FailOpenArgumentParser(argparse.ArgumentParser):
    """ArgumentParser subclass that converts parse errors into Exception."""

    def error(self, message: str) -> NoReturn:
        raise _ArgumentParseError(message)


def _short_hash(value: str) -> str:
    """Return a short non-reversible SHA-256 prefix for correlation."""
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:12]


def _is_real_int(value: Any) -> bool:
    """Return True for integers excluding booleans."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_path_like(value: str) -> bool:
    """Return True if a string contains path separators, drive/URI colons, or traversal."""
    return "/" in value or "\\" in value or ":" in value or ".." in value


def _validate_hook_event_name(value: Any) -> dict[str, Any] | None:
    """Accept only hook event names from ALLOWED_HOOK_EVENT_NAMES."""
    if not isinstance(value, str):
        return None
    if SECRET_PATTERN.search(value):
        return {"redacted": True, "len_chars": len(value)}
    if value in ALLOWED_HOOK_EVENT_NAMES:
        return {"value": value, "truncated": False}
    return {"rejected": True, "reason": "unrecognized_event", "len_chars": len(value)}


def _validate_identifier(
    value: Any,
    pattern: re.Pattern[str],
    max_len: int = MAX_SAFE_STR_LEN,
) -> dict[str, Any] | None:
    """Validate a model or tool identifier; reject secrets, paths, and free-form text."""
    if not isinstance(value, str):
        return None
    if SECRET_PATTERN.search(value):
        return {"redacted": True, "len_chars": len(value)}
    if len(value) > max_len:
        return {"rejected": True, "reason": "too_long", "len_chars": len(value)}
    if _is_path_like(value):
        return {"rejected": True, "reason": "path_like", "len_chars": len(value)}
    if pattern.fullmatch(value) is None:
        return {"rejected": True, "reason": "invalid_format", "len_chars": len(value)}
    return {"value": value, "truncated": False}


def _summarize_text_field(value: Any) -> dict[str, Any]:
    """Summarize a free-text field without persisting its contents."""
    if not isinstance(value, str):
        return {"type": type(value).__name__}
    return {
        "len_chars": len(value),
        "len_lines": value.count("\n") + (1 if value else 0),
        "non_empty": bool(value),
        "redacted": bool(SECRET_PATTERN.search(value)),
    }


def _summarize_transcript_path(value: Any) -> dict[str, Any]:
    """Inspect a transcript path without recording machine-specific directories or suffixes."""
    if not isinstance(value, str) or not value:
        return {"present": False}
    try:
        path = Path(value)
        exists = path.exists()
        size_bytes = path.stat().st_size if exists else None
        raw_suffix = path.suffix.lower()
        if not raw_suffix:
            suffix = ""
        elif raw_suffix in ALLOWED_TRANSCRIPT_SUFFIXES:
            suffix = raw_suffix
        else:
            suffix = "<other>"
        file_name = path.name if path.name in KNOWN_TRANSCRIPT_FILENAMES else "<other>"
        return {
            "present": True,
            "exists": exists,
            "suffix": suffix,
            "file_name": file_name,
            "size_bytes": size_bytes,
        }
    except (OSError, ValueError):
        return {"present": True, "exists": False}


def _normalize_path_for_compare(value: str) -> str:
    """Normalize path separators and casing for workspace equality checks only."""
    return os.path.normcase(os.path.normpath(value))


def extract_allowed_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract ONLY explicitly allowlisted metadata paths from a hook payload.

    Any nested keys or values outside these explicit paths are ignored so
    arbitrary nested keys, secrets, prompts, outputs, and local paths cannot
    leak into diagnostic logs.
    """
    meta: dict[str, Any] = {}

    # Exact path: hookEventName (closed allowlist)
    event_name = _validate_hook_event_name(payload.get("hookEventName"))
    if event_name is not None:
        meta["hookEventName"] = event_name

    # Exact path: modelName (strict identifier validation)
    model_name = _validate_identifier(payload.get("modelName"), MODEL_NAME_PATTERN, max_len=80)
    if model_name is not None:
        meta["modelName"] = model_name

    # Exact paths: conversationId / rootConversationId (hashed only)
    for conv_key in ("conversationId", "rootConversationId"):
        raw_id = payload.get(conv_key)
        if isinstance(raw_id, str) and raw_id:
            meta[conv_key] = {"id_hash": _short_hash(raw_id), "len_chars": len(raw_id)}

    # Exact path: stepIdx
    step_idx = payload.get("stepIdx")
    if _is_real_int(step_idx) and step_idx >= 0:
        meta["stepIdx"] = step_idx

    # Exact paths under toolCall: toolCall.name, toolCall.id (hashed), toolCall.args (count only)
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        tc_meta: dict[str, Any] = {}
        tc_name = _validate_identifier(tool_call.get("name"), TOOL_NAME_PATTERN, max_len=80)
        if tc_name is not None:
            tc_meta["name"] = tc_name
        tc_id = tool_call.get("id")
        if isinstance(tc_id, str) and tc_id:
            tc_meta["id_hash"] = _short_hash(tc_id)
        tc_args = tool_call.get("args")
        if isinstance(tc_args, dict):
            tc_meta["args_key_count"] = len(tc_args)
        elif tc_args is not None:
            tc_meta["args_type"] = type(tc_args).__name__
        meta["toolCall"] = tc_meta

    # Exact path: transcriptPath (no full directory path stored)
    if "transcriptPath" in payload:
        meta["transcriptPath"] = _summarize_transcript_path(payload.get("transcriptPath"))

    # Exact path: workspacePaths (count only, no raw paths)
    workspace_paths = payload.get("workspacePaths")
    normalized_workspaces: set[str] = set()
    if isinstance(workspace_paths, list):
        meta["workspacePaths"] = {"count": len(workspace_paths)}
        for wp in workspace_paths:
            if isinstance(wp, str) and wp:
                normalized_workspaces.add(_normalize_path_for_compare(wp))

    # Exact path: cwd (boolean match only, no raw path)
    cwd_val = payload.get("cwd")
    if isinstance(cwd_val, str) and cwd_val:
        matches_ws = (
            _normalize_path_for_compare(cwd_val) in normalized_workspaces
            if normalized_workspaces
            else None
        )
        meta["cwd"] = {"present": True, "matches_workspace": matches_ws}

    # Exact path: artifactDirectoryPath (presence only, no raw path)
    if "artifactDirectoryPath" in payload:
        meta["artifactDirectoryPath"] = {
            "present": isinstance(payload.get("artifactDirectoryPath"), str)
            and bool(payload.get("artifactDirectoryPath"))
        }

    # Exact paths: lastUserInput, result, error (metadata counts & redaction flag only)
    for text_key in ("lastUserInput", "result", "error"):
        if text_key in payload:
            meta[text_key] = _summarize_text_field(payload.get(text_key))

    return meta


def inspect_stdin_payload(raw_stdin: str) -> dict[str, Any]:
    """Build a sanitized diagnostic record from raw stdin JSON."""
    now_utc = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "captured_at_utc": now_utc,
        "inspector_version": INSPECTOR_VERSION,
        "stdin_len_bytes": len(raw_stdin.encode("utf-8", errors="replace")),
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

    if not isinstance(payload, dict):
        record["parse_status"] = "unexpected_root_type"
        record["root_type"] = type(payload).__name__
        return record

    known_keys = sorted(k for k in payload.keys() if isinstance(k, str) and k in KNOWN_TOP_LEVEL_KEYS)
    unknown_count = sum(
        1 for k in payload.keys() if not (isinstance(k, str) and k in KNOWN_TOP_LEVEL_KEYS)
    )

    record["parse_status"] = "ok"
    record["top_level_key_count"] = len(payload)
    record["known_top_level_keys"] = known_keys
    record["unknown_top_level_key_count"] = unknown_count
    record["metadata"] = extract_allowed_metadata(payload)
    return record


def resolve_log_path(explicit_log_path: Path | None = None) -> Path:
    """Resolve destination log path (CLI flag > env var > default workspace log)."""
    if explicit_log_path is not None:
        return explicit_log_path
    env_path = os.environ.get(LOG_PATH_ENV_VAR, "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_LOG_FILE


def append_log(record: dict[str, Any], log_path: Path = DEFAULT_LOG_FILE) -> None:
    """Append one sanitized JSON line to the diagnostic log."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = _FailOpenArgumentParser(
        description="Read-only, fail-open Antigravity hook metadata inspector."
    )
    parser.add_argument(
        "--log-path",
        type=str,
        default=None,
        help=f"Optional override log file path (overrides {LOG_PATH_ENV_VAR}).",
    )
    args = parser.parse_args(argv)
    if args.log_path is not None and not args.log_path.strip():
        raise _ArgumentParseError("log-path must not be empty")
    return args


def main(argv: list[str] | None = None) -> int:
    """Read stdin, log allowlisted metadata, emit no-op JSON, fail open."""
    try:
        args = _parse_args(argv)
        explicit_log = Path(args.log_path) if args.log_path is not None else None
        log_path = resolve_log_path(explicit_log)
        raw_stdin = sys.stdin.read()
        record = inspect_stdin_payload(raw_stdin)
        append_log(record, log_path=log_path)
    except Exception:
        # Fail-open contract: never break or stall the host coding agent.
        # Intentionally does NOT catch BaseException so --help SystemExit(0)
        # and KeyboardInterrupt propagate normally.
        pass

    # Always return an empty JSON object (no-op: do not modify or block anything).
    sys.stdout.write("{}\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
