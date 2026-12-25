#!/usr/bin/env python3
"""Controlled synthetic runner for inspector/hook_inspector.py.

Feeds realistic, live-style Antigravity PostToolUse payloads (never real
secrets) through the inspector subprocess using an isolated temporary log file.
Leaves any live logs/hook_events.jsonl completely untouched.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSPECTOR = ROOT / "inspector" / "hook_inspector.py"

SYNTHETIC_SECRET = "sk-synthetic0123456789abcdefghij"
PRIVATE_MARKER = "PRIVATE_MARKER_DO_NOT_LOG_98765"


def build_synthetic_cases(transcript_path: Path) -> list[tuple[str, str]]:
    return [
        (
            "post_tool_use_live_style",
            json.dumps(
                {
                    "artifactDirectoryPath": str(transcript_path.parent / "artifacts"),
                    "conversationId": "00000000-0000-0000-0000-000000000001",
                    "cwd": str(transcript_path.parent),
                    "error": "",
                    "hookEventName": "PostToolUse",
                    "lastUserInput": f"Synthetic prompt {PRIVATE_MARKER}",
                    "modelName": "synthetic-model",
                    "result": f"Ran 1 test in 0.001s\nOK\n{PRIVATE_MARKER}",
                    "rootConversationId": "00000000-0000-0000-0000-000000000001",
                    "stepIdx": 7,
                    "toolCall": {
                        "name": "run_command",
                        "id": "call_synthetic_001",
                        "args": {
                            "CommandLine": f"echo {PRIVATE_MARKER}",
                            "WaitMsBeforeAsync": 5000,
                            "secretNestedKey": PRIVATE_MARKER,
                        },
                    },
                    "transcriptPath": str(transcript_path),
                    "workspacePaths": [str(transcript_path.parent)],
                }
            ),
        ),
        (
            "secret_redaction_check",
            json.dumps(
                {
                    "hookEventName": "PostToolUse",
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": "echo test"},
                    },
                    "result": f"API_KEY={SYNTHETIC_SECRET}",
                    "error": "",
                }
            ),
        ),
        ("invalid_json_fail_open", "{not valid json"),
        ("empty_stdin_fail_open", ""),
    ]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="contextos_hook_test_") as tmp:
        tmp_dir = Path(tmp)
        log_path = tmp_dir / "synthetic_hook_events.jsonl"
        fake_transcript = tmp_dir / "transcript.jsonl"
        fake_transcript.write_text("{}\n", encoding="utf-8")

        env = os.environ.copy()
        env["CONTEXTOS_HOOK_LOG_PATH"] = str(log_path)

        cases = build_synthetic_cases(fake_transcript)
        for name, payload in cases:
            proc = subprocess.run(
                [sys.executable, str(INSPECTOR)],
                input=payload,
                text=True,
                capture_output=True,
                cwd=str(tmp_dir),
                env=env,
                timeout=10,
                check=False,
            )
            ok = proc.returncode == 0 and proc.stdout.strip() == "{}"
            print(
                f"[{name}] exit={proc.returncode} stdout={proc.stdout.strip()!r} "
                f"stderr={proc.stderr.strip()!r} pass={ok}"
            )
            if not ok:
                return 1

        raw_log = log_path.read_text(encoding="utf-8")
        records = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
        assert len(records) == len(cases), f"Expected {len(cases)} records, got {len(records)}"
        assert SYNTHETIC_SECRET not in raw_log, "Synthetic secret leaked into log!"
        assert PRIVATE_MARKER not in raw_log, "Private marker leaked into log!"
        assert "secretNestedKey" not in raw_log, "Arbitrary nested key leaked into log!"
        assert records[0]["metadata"]["toolCall"]["name"]["value"] == "run_command"
        assert records[1]["metadata"]["result"]["redacted"] is True
        assert records[2]["parse_status"] == "invalid_json"
        assert records[3]["parse_status"] == "empty_stdin"
        print("[log_verification] All isolated log assertions passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
