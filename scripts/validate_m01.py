#!/usr/bin/env python3
"""ContextOS M1.0: Read-only diagnostic script for a single transcript file.

Accepts explicit CLI paths only. Never hardcodes conversation identifiers,
never hardcodes workspace markers, and never scans sibling conversation
directories.

Outputs ONLY sanitized structural metrics, lengths, counts, timestamps, and
raw token usage integers.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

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


def read_jsonl_records(path: Path) -> tuple[list[dict[str, Any]], int, bool]:
    """Read a JSONL file in read-only mode.

    Returns (parsed_dicts, invalid_line_count, ends_with_newline).
    """
    raw = path.read_bytes()
    ends_with_nl = raw.endswith(b"\n") if raw else False
    text = raw.decode("utf-8", errors="replace")
    records: list[dict[str, Any]] = []
    invalid = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            invalid += 1
    return records, invalid, ends_with_nl


def analyze_freshness_and_order(
    compact_path: Path, full_path: Path | None = None
) -> dict[str, Any]:
    """Summarize record counts, ordering, and file metadata for one transcript."""
    if not compact_path.exists():
        return {"exists": False}

    st_c = compact_path.stat()
    st_f = full_path.stat() if (full_path is not None and full_path.exists()) else None
    records, invalid, ends_with_nl = read_jsonl_records(compact_path)

    steps = [r.get("step_index") for r in records]
    monotonic = all(
        isinstance(steps[i], int)
        and isinstance(steps[i + 1], int)
        and steps[i] <= steps[i + 1]
        for i in range(len(steps) - 1)
    )
    step_counts = Counter(steps)
    dup_steps = {str(k): v for k, v in step_counts.items() if v > 1}

    return {
        "exists": True,
        "compact_file_name": compact_path.name,
        "compact_size_bytes": st_c.st_size,
        "compact_ends_with_newline": ends_with_nl,
        "full_exists": bool(st_f),
        "full_size_bytes": st_f.st_size if st_f else None,
        "record_count": len(records),
        "invalid_json_lines": invalid,
        "step_indices_monotonic": monotonic,
        "duplicate_step_indices": dup_steps,
        "statuses": dict(Counter(r.get("status") for r in records)),
        "types": dict(Counter(r.get("type") for r in records)),
        "sources": dict(Counter(r.get("source") for r in records)),
    }


def extract_token_table(compact_path: Path) -> dict[str, Any]:
    """Extract raw per-record token metadata from PLANNER_RESPONSE records."""
    if not compact_path.exists():
        return {"exists": False}
    records, _, _ = read_jsonl_records(compact_path)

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
        extra: dict[str, Any] = {}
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


def compare_storage(
    compact_path: Path,
    full_path: Path | None = None,
    steps_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare truncated records across compact transcript, full transcript, and step outputs."""
    if not compact_path.exists():
        return {"exists": False}

    c_recs, _, _ = read_jsonl_records(compact_path)
    f_by_step: dict[Any, dict[str, Any]] = {}
    full_total = None
    if full_path is not None and full_path.exists():
        f_recs, _, _ = read_jsonl_records(full_path)
        full_total = len(f_recs)
        f_by_step = {r.get("step_index"): r for r in f_recs}

    comparisons: list[dict[str, Any]] = []
    for cr in c_recs:
        tf = cr.get("truncated_fields")
        if not tf:
            continue
        step = cr.get("step_index")
        fr = f_by_step.get(step, {})
        c_content = cr.get("content", "") if isinstance(cr.get("content"), str) else ""
        f_content = fr.get("content", "") if isinstance(fr.get("content"), str) else ""
        step_out = (steps_dir / str(step) / "output.txt") if steps_dir is not None else None
        out_exists = bool(step_out is not None and step_out.exists())
        comparisons.append(
            {
                "step_index": step,
                "type": cr.get("type"),
                "truncated_fields": tf,
                "compact_content_chars": len(c_content),
                "full_content_chars": len(f_content) if full_total is not None else None,
                "full_has_truncated_fields": bool(fr.get("truncated_fields"))
                if full_total is not None
                else None,
                "step_output_txt_exists": out_exists,
                "step_output_txt_bytes": step_out.stat().st_size if out_exists and step_out else None,
            }
        )

    return {
        "compact_total_records": len(c_recs),
        "full_total_records": full_total,
        "truncated_record_count": len(comparisons),
        "comparisons": comparisons,
    }


def extract_exit_code_records(compact_path: Path) -> list[dict[str, Any]]:
    """Return step index and exit_code summaries without persisting command outputs."""
    if not compact_path.exists():
        return []
    recs, _, _ = read_jsonl_records(compact_path)
    out: list[dict[str, Any]] = []
    for r in recs:
        if "exit_code" in r:
            content = r.get("content", "") if isinstance(r.get("content"), str) else ""
            out.append(
                {
                    "step_index": r.get("step_index"),
                    "exit_code": r.get("exit_code"),
                    "content_chars": len(content),
                }
            )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect a single Antigravity JSONL transcript without scanning sibling sessions."
    )
    parser.add_argument(
        "--transcript",
        type=Path,
        required=True,
        help="Path to a single compact transcript JSONL file.",
    )
    parser.add_argument(
        "--full-transcript",
        type=Path,
        default=None,
        help="Optional path to the companion full transcript JSONL file.",
    )
    parser.add_argument(
        "--steps-dir",
        type=Path,
        default=None,
        help="Optional path to the companion steps/ directory for spilled output checks.",
    )
    args = parser.parse_args(argv)

    if not args.transcript.exists():
        print(json.dumps({"exists": False, "file_name": args.transcript.name}, indent=2))
        return 1

    report = {
        "freshness": analyze_freshness_and_order(args.transcript, args.full_transcript),
        "tokens": extract_token_table(args.transcript),
        "storage": compare_storage(args.transcript, args.full_transcript, args.steps_dir),
        "exit_codes": extract_exit_code_records(args.transcript),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
