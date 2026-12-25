#!/usr/bin/env python3
"""ContextOS M0.1: Read-only live validation diagnostic script.

Performs read-only checks on the current Antigravity conversation transcript
and (optionally) locates the immediately preceding M0 conversation in the same
workspace (D:\\ContextWeb) without inspecting unrelated conversations.

Outputs ONLY sanitized structural metrics, lengths, counts, timestamps, and
token usage integers. Never prints raw secrets, raw file contents, or raw
prompts from unrelated conversations.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

BRAIN_ROOT = Path(os.path.expandvars(r"%USERPROFILE%\.gemini\antigravity\brain"))
CURRENT_CONV_ID = "f79bd3c2-0076-4380-9cd6-b833e66f8502"
WORKSPACE_MARKER = "contextweb"

TOKEN_INTEREST_KEYS = (
    "token",
    "cache",
    "usage",
    "reason",
    "think",
    "request",
    "response",
    "model",
    "id",
    "created",
    "step",
)


def short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:12]


def read_jsonl_records(path: Path) -> tuple[list[dict[str, Any]], int, bool]:
    """Read a JSONL file concurrently in read-only mode.

    Returns (parsed_dicts, invalid_line_count, ends_with_newline).
    """
    raw = path.read_bytes()
    ends_with_nl = raw.endswith(b"\n") if raw else False
    text = raw.decode("utf-8", errors="replace")
    records: list[dict[str, Any]] = []
    invalid = 0
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            invalid += 1
    return records, invalid, ends_with_nl


def analyze_freshness_and_order(conv_dir: Path) -> dict[str, Any]:
    logs_dir = conv_dir / ".system_generated" / "logs"
    compact = logs_dir / "transcript.jsonl"
    full = logs_dir / "transcript_full.jsonl"
    if not compact.exists():
        return {"exists": False}

    st_c = compact.stat()
    st_f = full.stat() if full.exists() else None
    records, invalid, ends_with_nl = read_jsonl_records(compact)

    steps = [r.get("step_index") for r in records]
    monotonic = all(
        isinstance(steps[i], int)
        and isinstance(steps[i + 1], int)
        and steps[i] <= steps[i + 1]
        for i in range(len(steps) - 1)
    )

    timeline: list[dict[str, Any]] = []
    for r in records[:25]:
        tcs = r.get("tool_calls")
        timeline.append(
            {
                "step_index": r.get("step_index"),
                "type": r.get("type"),
                "source": r.get("source"),
                "status": r.get("status"),
                "created_at": r.get("created_at"),
                "has_tool_calls": isinstance(tcs, list) and len(tcs) > 0,
                "tool_call_count": len(tcs) if isinstance(tcs, list) else 0,
                "has_exit_code": "exit_code" in r,
                "exit_code": r.get("exit_code"),
                "content_len": len(r.get("content", "")) if isinstance(r.get("content"), str) else 0,
                "truncated_fields": r.get("truncated_fields"),
            }
        )

    # Check consecutive duplicate step_index values (rewrite vs append hint).
    step_counts = Counter(steps)
    dup_steps = {str(k): v for k, v in step_counts.items() if v > 1}

    return {
        "exists": True,
        "compact_size_bytes": st_c.st_size,
        "compact_st_ino": st_c.st_ino,
        "compact_ends_with_newline": ends_with_nl,
        "full_exists": full.exists(),
        "full_size_bytes": st_f.st_size if st_f else None,
        "full_st_ino": st_f.st_ino if st_f else None,
        "record_count": len(records),
        "invalid_json_lines": invalid,
        "step_indices_monotonic": monotonic,
        "duplicate_step_indices": dup_steps,
        "statuses": dict(Counter(r.get("status") for r in records)),
        "types": dict(Counter(r.get("type") for r in records)),
        "sources": dict(Counter(r.get("source") for r in records)),
        "timeline_sample": timeline,
    }


def extract_token_table(conv_dir: Path) -> dict[str, Any]:
    compact = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
    if not compact.exists():
        return {"exists": False}
    records, _, _ = read_jsonl_records(compact)

    rows: list[dict[str, Any]] = []
    all_planner_keys: set[str] = set()
    for r in records:
        if r.get("type") != "PLANNER_RESPONSE":
            continue
        all_planner_keys.update(r.keys())
        tcs = r.get("tool_calls")
        thinking = r.get("thinking")
        row: dict[str, Any] = {
            "step_index": r.get("step_index"),
            "created_at": r.get("created_at"),
            "model": r.get("model"),
            "input_tokens": r.get("input_tokens"),
            "cache_read_tokens": r.get("cache_read_tokens"),
            "output_tokens": r.get("output_tokens"),
            "thinking_chars": len(thinking) if isinstance(thinking, str) else 0,
            "content_chars": len(r.get("content", "")) if isinstance(r.get("content"), str) else 0,
            "tool_call_count": len(tcs) if isinstance(tcs, list) else 0,
        }
        # Capture any unexpected token/cache/id/reasoning keys (value only if numeric/bool/model).
        extra = {}
        for k in r.keys():
            if k in row or k in ("type", "source", "status", "content", "thinking", "tool_calls"):
                continue
            if any(h in k.lower() for h in TOKEN_INTEREST_KEYS):
                v = r.get(k)
                if isinstance(v, (int, float, bool)) or v is None:
                    extra[k] = v
                else:
                    extra[k] = f"<{type(v).__name__}:len={len(str(v))}>"
        if extra:
            row["extra_fields"] = extra
        rows.append(row)

    return {
        "planner_response_count": len(rows),
        "all_planner_keys": sorted(all_planner_keys),
        "rows": rows,
    }


def compare_storage(conv_dir: Path) -> dict[str, Any]:
    logs_dir = conv_dir / ".system_generated" / "logs"
    steps_dir = conv_dir / ".system_generated" / "steps"
    compact_p = logs_dir / "transcript.jsonl"
    full_p = logs_dir / "transcript_full.jsonl"
    if not compact_p.exists() or not full_p.exists():
        return {"exists": False}

    c_recs, _, _ = read_jsonl_records(compact_p)
    f_recs, _, _ = read_jsonl_records(full_p)
    f_by_step = {r.get("step_index"): r for r in f_recs}

    comparisons: list[dict[str, Any]] = []
    for cr in c_recs:
        tf = cr.get("truncated_fields")
        step = cr.get("step_index")
        if not tf:
            continue
        fr = f_by_step.get(step, {})
        c_content = cr.get("content", "") if isinstance(cr.get("content"), str) else ""
        f_content = fr.get("content", "") if isinstance(fr.get("content"), str) else ""
        step_out = steps_dir / str(step) / "output.txt"
        comparisons.append(
            {
                "step_index": step,
                "type": cr.get("type"),
                "truncated_fields": tf,
                "compact_content_chars": len(c_content),
                "full_content_chars": len(f_content),
                "compact_eq_full": c_content == f_content,
                "full_has_truncated_fields": bool(fr.get("truncated_fields")),
                "step_output_txt_exists": step_out.exists(),
                "step_output_txt_bytes": step_out.stat().st_size if step_out.exists() else None,
                "step_output_txt_chars": len(step_out.read_text(encoding="utf-8", errors="replace"))
                if step_out.exists()
                else None,
            }
        )

    # Also list any steps/<n>/output.txt files even if not marked truncated
    step_outputs = []
    if steps_dir.exists():
        for out_file in sorted(steps_dir.glob("*/output.txt")):
            step_num = out_file.parent.name
            step_outputs.append(
                {
                    "step": step_num,
                    "bytes": out_file.stat().st_size,
                }
            )

    return {
        "compact_total_records": len(c_recs),
        "full_total_records": len(f_recs),
        "truncated_record_count": len(comparisons),
        "comparisons": comparisons,
        "step_output_files": step_outputs,
    }


def locate_m0_conversation() -> dict[str, Any]:
    """Locate sibling conversation belonging to D:\\ContextWeb ONLY.

    Stops reading any candidate immediately if it does not match D:\\ContextWeb.
    Never emits raw contents of unrelated conversations.
    """
    if not BRAIN_ROOT.exists():
        return {"found": False, "reason": "brain_root_missing"}

    candidates = []
    denied_dirs = 0
    try:
        entries = list(BRAIN_ROOT.iterdir())
    except OSError as exc:
        return {"found": False, "reason": f"brain_root_unreadable: {type(exc).__name__}"}

    for d in entries:
        if d.name == CURRENT_CONV_ID:
            continue
        try:
            if not d.is_dir():
                continue
            tp = d / ".system_generated" / "logs" / "transcript.jsonl"
            if tp.exists():
                candidates.append(d)
        except OSError:
            denied_dirs += 1
            continue
    if not candidates and denied_dirs > 0:
        return {
            "found": False,
            "reason": "sibling_dirs_access_denied",
            "denied_dir_count": denied_dirs,
            "note": "Sandbox denies read access to sibling conversation directories.",
        }
    candidates.sort(key=lambda d: d.stat().st_mtime, reverse=True)

    checked = 0
    matched: list[Path] = []
    for d in candidates[:5]:
        checked += 1
        tpath = d / ".system_generated" / "logs" / "transcript.jsonl"
        try:
            head_text = tpath.read_text(encoding="utf-8", errors="replace")[:16000].lower()
        except OSError:
            continue
        if WORKSPACE_MARKER in head_text and ("m0" in head_text or "hook_inspector" in head_text):
            matched.append(d)

    if not matched:
        return {"found": False, "candidates_checked": checked}

    m0_dir = matched[0]
    tpath = m0_dir / ".system_generated" / "logs" / "transcript.jsonl"
    recs, invalid, _ = read_jsonl_records(tpath)

    user_inputs = [r for r in recs if r.get("type") == "USER_INPUT"]
    files_written = 0
    files_edited = 0
    commands_run = 0
    exit_codes: Counter[str] = Counter()
    unittest_pass = 0
    unittest_fail = 0
    last_ops = []

    for r in recs:
        tcs = r.get("tool_calls")
        if isinstance(tcs, list):
            for tc in tcs:
                if not isinstance(tc, dict):
                    continue
                name = tc.get("name")
                if name == "write_file":
                    files_written += 1
                elif name == "edit_file":
                    files_edited += 1
                elif name == "run_command":
                    commands_run += 1
        if "exit_code" in r:
            exit_codes[str(r.get("exit_code"))] += 1
        c = r.get("content", "")
        if isinstance(c, str):
            if "Ran 1 test" in c and "\nOK" in c:
                unittest_pass += 1
            if "FAILED (failures=" in c or "AssertionError" in c:
                unittest_fail += 1

    for r in recs[-6:]:
        tcs = r.get("tool_calls")
        last_ops.append(
            {
                "step_index": r.get("step_index"),
                "type": r.get("type"),
                "status": r.get("status"),
                "tool_names": [tc.get("name") for tc in tcs if isinstance(tc, dict)] if isinstance(tcs, list) else [],
                "exit_code": r.get("exit_code"),
            }
        )

    return {
        "found": True,
        "conversation_id_hash": short_hash(m0_dir.name),
        "candidates_checked": checked,
        "matched_count": len(matched),
        "record_count": len(recs),
        "invalid_json_lines": invalid,
        "user_input_count": len(user_inputs),
        "user_input_steps": [r.get("step_index") for r in user_inputs],
        "files_written_calls": files_written,
        "files_edited_calls": files_edited,
        "commands_run_calls": commands_run,
        "recorded_exit_codes": dict(exit_codes),
        "unittest_pass_signals": unittest_pass,
        "unittest_fail_signals": unittest_fail,
        "last_recorded_ops": last_ops,
        "token_table": extract_token_table(m0_dir),
        "storage_comparison": compare_storage(m0_dir),
    }


def extract_exit_code_records(conv_dir: Path) -> list[dict[str, Any]]:
    tpath = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
    recs, _, _ = read_jsonl_records(tpath)
    out = []
    for r in recs:
        if "exit_code" in r:
            c = r.get("content", "") if isinstance(r.get("content"), str) else ""
            preview = c.splitlines()[0][:120] if c else ""
            out.append(
                {
                    "step_index": r.get("step_index"),
                    "exit_code": r.get("exit_code"),
                    "first_line_len": len(preview),
                    "has_lastexitcode_7": "LASTEXITCODE=7" in c,
                    "has_hook_test_m01": "HOOK_TEST_M01" in c,
                }
            )
    return out


def main() -> int:
    curr_dir = BRAIN_ROOT / CURRENT_CONV_ID
    report = {
        "current_conv_id_hash": short_hash(CURRENT_CONV_ID),
        "freshness": analyze_freshness_and_order(curr_dir),
        "current_tokens": extract_token_table(curr_dir),
        "current_storage": compare_storage(curr_dir),
        "current_exit_codes": extract_exit_code_records(curr_dir),
        "m0_recovery": locate_m0_conversation(),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
