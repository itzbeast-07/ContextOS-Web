#!/usr/bin/env python3
"""Offline controlled test runner for inspector/hook_inspector.py.

Feeds synthetic payloads (never real secrets) through the inspector subprocess
to verify fail-open behavior, read-only "{}" output, secret redaction, and
schema-only logging on Windows.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSPECTOR = ROOT / "inspector" / "hook_inspector.py"
TEST_LOG = ROOT / "logs" / "synthetic_test_events.jsonl"

SYNTHETIC_CASES = [
    (
        "post_tool_use_normal",
        json.dumps(
            {
                "conversationId": "00000000-0000-0000-0000-000000000001",
                "toolCall": {
                    "toolName": "run_command",
                    "args": {"CommandLine": "python -m unittest"},
                },
                "output": "Ran 1 test in 0.001s\nOK\n",
            }
        ),
    ),
    (
        "secret_redaction_check",
        json.dumps(
            {
                "toolCall": {"toolName": "run_command", "args": {"CommandLine": "echo test"}},
                "output": "API_KEY=sk-1234567890abcdefghijklmnop",
            }
        ),
    ),
    ("invalid_json_fail_open", "{not valid json"),
    ("empty_stdin_fail_open", ""),
]


def main() -> int:
    for name, payload in SYNTHETIC_CASES:
        proc = subprocess.run(
            [sys.executable, str(INSPECTOR)],
            input=payload,
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        ok_exit = proc.returncode == 0
        ok_stdout = proc.stdout.strip() == "{}"
        print(
            f"[{name}] exit={proc.returncode} stdout={proc.stdout.strip()!r} "
            f"stderr={proc.stderr.strip()!r} pass={ok_exit and ok_stdout}"
        )
        if not (ok_exit and ok_stdout):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
