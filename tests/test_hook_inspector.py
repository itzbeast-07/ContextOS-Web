"""Automated unittest suite for inspector/hook_inspector.py."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSPECTOR = ROOT / "inspector" / "hook_inspector.py"
LIVE_LOG = ROOT / "logs" / "hook_events.jsonl"

SYNTHETIC_API_SECRET = "sk-synthetic99998888777766665555"
PRIVATE_MARKER = "CONFIDENTIAL_VALUE_MUST_NOT_APPEAR"
ARBITRARY_NESTED_KEY = "arbitrary_nested_key_xyz_42"
ARBITRARY_TOP_KEY = "unexpected_top_level_key_abc_99"


def _run_inspector(
    payload: str,
    *,
    cwd: Path,
    log_path: Path,
    extra_args: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["CONTEXTOS_HOOK_LOG_PATH"] = str(log_path)
    cmd = [sys.executable, str(INSPECTOR)]
    if extra_args:
        cmd.extend(extra_args)
    return subprocess.run(
        cmd,
        input=payload,
        text=True,
        capture_output=True,
        cwd=str(cwd),
        env=env,
        timeout=10,
        check=False,
    )


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class TestHookInspector(unittest.TestCase):
    def setUp(self) -> None:
        # Use a per-test synthetic conversation ID hash to assert isolation
        # without racing against a live Antigravity PostToolUse hook writing
        # unrelated real events concurrently to logs/hook_events.jsonl.
        self._test_conv_id = str(uuid.uuid4())
        self._test_conv_hash = hashlib.sha256(
            self._test_conv_id.encode("utf-8")
        ).hexdigest()[:12]

    def _assert_not_in_live_log(self, markers: tuple[str, ...]) -> None:
        if not LIVE_LOG.exists():
            return
        raw_live = LIVE_LOG.read_text(encoding="utf-8", errors="replace")
        for marker in markers:
            self.assertNotIn(
                marker,
                raw_live,
                f"Test marker {marker!r} leaked into live hook log!",
            )

    def tearDown(self) -> None:
        self._assert_not_in_live_log(
            (
                self._test_conv_hash,
                SYNTHETIC_API_SECRET,
                PRIVATE_MARKER,
                ARBITRARY_NESTED_KEY,
                ARBITRARY_TOP_KEY,
            )
        )

    def test_valid_live_style_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            log_path = tmp_dir / "events.jsonl"
            workspace_dir = tmp_dir / "sample workspace"
            workspace_dir.mkdir()
            transcript_path = tmp_dir / "transcript.jsonl"
            transcript_path.write_text("{}\n", encoding="utf-8")

            payload = json.dumps(
                {
                    "artifactDirectoryPath": str(tmp_dir / "artifacts"),
                    "conversationId": self._test_conv_id,
                    "cwd": str(workspace_dir),
                    "error": "",
                    "hookEventName": "PostToolUse",
                    "lastUserInput": f"User request {PRIVATE_MARKER}",
                    "modelName": "synthetic-model",
                    "result": f"line1\nline2\n{PRIVATE_MARKER}",
                    "rootConversationId": self._test_conv_id,
                    "stepIdx": 12,
                    "toolCall": {
                        "name": "run_command",
                        "id": "call_12345",
                        "args": {"CommandLine": f"echo {PRIVATE_MARKER}", "WaitMsBeforeAsync": 5000},
                    },
                    "transcriptPath": str(transcript_path),
                    "workspacePaths": [str(workspace_dir)],
                }
            )
            proc = _run_inspector(payload, cwd=tmp_dir, log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            self.assertEqual(proc.stderr, "")

            raw_log = log_path.read_text(encoding="utf-8")
            self.assertNotIn(PRIVATE_MARKER, raw_log)
            self.assertNotIn(str(workspace_dir), raw_log)
            self.assertNotIn(str(transcript_path), raw_log)
            self.assertNotIn(self._test_conv_id, raw_log)
            self.assertNotIn("call_12345", raw_log)
            self.assertNotIn("CommandLine", raw_log)

            records = _read_jsonl(log_path)
            self.assertEqual(len(records), 1)
            rec = records[0]
            self.assertEqual(rec["parse_status"], "ok")
            self.assertEqual(rec["top_level_key_count"], 13)
            self.assertEqual(rec["unknown_top_level_key_count"], 0)
            meta = rec["metadata"]
            assert isinstance(meta, dict)
            self.assertEqual(meta["hookEventName"]["value"], "PostToolUse")
            self.assertEqual(meta["modelName"]["value"], "synthetic-model")
            self.assertEqual(meta["stepIdx"], 12)
            self.assertEqual(meta["toolCall"]["name"]["value"], "run_command")
            self.assertEqual(meta["toolCall"]["args_key_count"], 2)
            self.assertTrue(meta["cwd"]["matches_workspace"])
            self.assertEqual(meta["workspacePaths"]["count"], 1)
            self.assertTrue(meta["transcriptPath"]["exists"])
            self.assertEqual(meta["transcriptPath"]["file_name"], "transcript.jsonl")
            self.assertFalse(meta["error"]["non_empty"])
            self.assertTrue(meta["result"]["non_empty"])

    def test_empty_input_fails_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            proc = _run_inspector("", cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            rec = _read_jsonl(log_path)[0]
            self.assertEqual(rec["parse_status"], "empty_stdin")

    def test_invalid_json_fails_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            proc = _run_inspector("{not-valid-json", cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            rec = _read_jsonl(log_path)[0]
            self.assertEqual(rec["parse_status"], "invalid_json")
            self.assertEqual(rec["error_type"], "JSONDecodeError")

    def test_unexpected_root_json_type_fails_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            proc = _run_inspector('["a", "b"]', cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            rec = _read_jsonl(log_path)[0]
            self.assertEqual(rec["parse_status"], "unexpected_root_type")
            self.assertEqual(rec["root_type"], "list")

    def test_nested_sensitive_values_and_arbitrary_keys_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            payload = json.dumps(
                {
                    ARBITRARY_TOP_KEY: {ARBITRARY_NESTED_KEY: PRIVATE_MARKER},
                    "toolCall": {
                        "name": "run_command",
                        "args": {
                            "password": PRIVATE_MARKER,
                            ARBITRARY_NESTED_KEY: {"deep": PRIVATE_MARKER},
                        },
                    },
                    "result": "ok",
                    "error": "",
                }
            )
            proc = _run_inspector(payload, cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")

            raw_log = log_path.read_text(encoding="utf-8")
            self.assertNotIn(PRIVATE_MARKER, raw_log)
            self.assertNotIn(ARBITRARY_NESTED_KEY, raw_log)
            self.assertNotIn(ARBITRARY_TOP_KEY, raw_log)
            self.assertNotIn("password", raw_log)

            rec = _read_jsonl(log_path)[0]
            self.assertEqual(rec["unknown_top_level_key_count"], 1)
            self.assertEqual(rec["metadata"]["toolCall"]["args_key_count"], 2)

    def test_synthetic_api_secrets_redacted_and_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            payload = json.dumps(
                {
                    "hookEventName": "PostToolUse",
                    "modelName": "synthetic-model",
                    "result": f"TOKEN={SYNTHETIC_API_SECRET}",
                    "error": f"Auth failed: Bearer {SYNTHETIC_API_SECRET}",
                    "lastUserInput": f"Use {SYNTHETIC_API_SECRET}",
                }
            )
            proc = _run_inspector(payload, cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")

            raw_log = log_path.read_text(encoding="utf-8")
            self.assertNotIn(SYNTHETIC_API_SECRET, raw_log)
            rec = _read_jsonl(log_path)[0]
            meta = rec["metadata"]
            self.assertTrue(meta["result"]["redacted"])
            self.assertTrue(meta["error"]["redacted"])
            self.assertTrue(meta["error"]["non_empty"])
            self.assertTrue(meta["lastUserInput"]["redacted"])

    def test_missing_optional_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            proc = _run_inspector("{}", cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            rec = _read_jsonl(log_path)[0]
            self.assertEqual(rec["parse_status"], "ok")
            self.assertEqual(rec["top_level_key_count"], 0)
            self.assertEqual(rec["metadata"], {})

    def test_logging_failure_fails_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Point log path at an existing directory so open(..., "a") raises an OSError.
            bad_log_path = Path(tmp) / "existing_dir"
            bad_log_path.mkdir()
            proc = _run_inspector(
                json.dumps({"hookEventName": "PostToolUse"}),
                cwd=Path(tmp),
                log_path=bad_log_path,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            self.assertEqual(proc.stderr, "")

    def test_cli_log_path_override_works_without_installed_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            env_log = tmp_dir / "env.jsonl"
            cli_log = tmp_dir / "cli.jsonl"
            proc = _run_inspector(
                json.dumps({"hookEventName": "PostToolUse", "toolCall": {"name": "read_file"}}),
                cwd=tmp_dir,
                log_path=env_log,
                extra_args=["--log-path", str(cli_log)],
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")
            self.assertFalse(env_log.exists())
            self.assertTrue(cli_log.exists())
            rec = _read_jsonl(cli_log)[0]
            self.assertEqual(rec["metadata"]["toolCall"]["name"]["value"], "read_file")

    def test_rejects_path_like_and_free_form_identifiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            payload = json.dumps(
                {
                    "hookEventName": "CustomPRIVATEEvent",
                    "modelName": "C:/Users/PRIVATE_MARKER/demo",
                    "toolCall": {
                        "name": "email=PRIVATE_NAME",
                    },
                    "transcriptPath": str(Path(tmp) / "notes.PRIVATE_SUFFIX"),
                }
            )
            proc = _run_inspector(payload, cwd=Path(tmp), log_path=log_path)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout.strip(), "{}")

            raw_log = log_path.read_text(encoding="utf-8")
            for forbidden in (
                "PRIVATE_MARKER",
                "PRIVATE_NAME",
                "PRIVATE_SUFFIX",
                "CustomPRIVATEEvent",
                "C:/Users",
                "email=",
                "notes.",
            ):
                self.assertNotIn(forbidden, raw_log)

            meta = _read_jsonl(log_path)[0]["metadata"]
            self.assertTrue(meta["hookEventName"]["rejected"])
            self.assertEqual(meta["hookEventName"]["reason"], "unrecognized_event")
            self.assertTrue(meta["modelName"]["rejected"])
            self.assertEqual(meta["modelName"]["reason"], "path_like")
            self.assertTrue(meta["toolCall"]["name"]["rejected"])
            self.assertEqual(meta["toolCall"]["name"]["reason"], "invalid_format")
            self.assertEqual(meta["transcriptPath"]["file_name"], "<other>")
            self.assertEqual(meta["transcriptPath"]["suffix"], "<other>")

    def test_preserves_supported_model_and_tool_identifiers(self) -> None:
        valid_models = [
            "gemini-helium-high",
            "gemini-2.5-flash",
            "claude-3.7-sonnet",
            "gpt-4o-mini",
        ]
        valid_tools = [
            "run_command",
            "read_file",
            "mcp__github__list_issues",
            "server.tool_name",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            for model, tool in zip(valid_models, valid_tools, strict=True):
                payload = json.dumps(
                    {
                        "hookEventName": "PostToolUse",
                        "modelName": model,
                        "toolCall": {"name": tool},
                    }
                )
                proc = _run_inspector(payload, cwd=Path(tmp), log_path=log_path)
                self.assertEqual(proc.returncode, 0)
                self.assertEqual(proc.stdout.strip(), "{}")

            records = _read_jsonl(log_path)
            self.assertEqual(
                [r["metadata"]["modelName"]["value"] for r in records], valid_models
            )
            self.assertEqual(
                [r["metadata"]["toolCall"]["name"]["value"] for r in records], valid_tools
            )

    def test_rejects_oversized_traversal_newline_and_secret_identifiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "events.jsonl"
            cases = [
                ("modelName", "a" * 81, "too_long"),
                ("modelName", "gemini..flash", "path_like"),
                ("modelName", "gemini-2.5-flash\nPRIVATE", "invalid_format"),
                ("modelName", f"bad {PRIVATE_MARKER}", "invalid_format"),
                ("modelName", SYNTHETIC_API_SECRET, "redacted"),
                ("toolName", "run_command\n", "invalid_format"),
                ("toolName", "C:\\Windows\\cmd.exe", "path_like"),
                ("toolName", "x" * 81, "too_long"),
            ]
            for kind, value, expected in cases:
                with self.subTest(kind=kind, expected=expected):
                    if kind == "modelName":
                        payload = json.dumps({"hookEventName": "PostToolUse", "modelName": value})
                    else:
                        payload = json.dumps(
                            {"hookEventName": "PostToolUse", "toolCall": {"name": value}}
                        )
                    proc = _run_inspector(payload, cwd=Path(tmp), log_path=log_path)
                    self.assertEqual(proc.returncode, 0)
                    self.assertEqual(proc.stdout.strip(), "{}")

            raw_log = log_path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE", raw_log)
            self.assertNotIn(SYNTHETIC_API_SECRET, raw_log)
            self.assertNotIn("cmd.exe", raw_log)
            self.assertNotIn("gemini..flash", raw_log)
            self.assertNotIn("a" * 81, raw_log)

            records = _read_jsonl(log_path)
            for rec, (kind, _, expected) in zip(records, cases, strict=True):
                meta = rec["metadata"]
                entry = meta["modelName"] if kind == "modelName" else meta["toolCall"]["name"]
                if expected == "redacted":
                    self.assertTrue(entry["redacted"])
                else:
                    self.assertTrue(entry["rejected"])
                    self.assertEqual(entry["reason"], expected)

    def test_malformed_cli_arguments_fail_open_without_writing_log(self) -> None:
        bad_arg_lists = [
            ["--log-path"],
            ["--log-path", ""],
            ["--log-path", "   "],
            ["--unknown-flag"],
            ["unexpected_positional"],
            ["--unknown-flag", "--log-path"],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            env_log = tmp_dir / "env.jsonl"
            for bad_args in bad_arg_lists:
                with self.subTest(bad_args=bad_args):
                    proc = _run_inspector(
                        json.dumps(
                            {
                                "conversationId": self._test_conv_id,
                                "hookEventName": "PostToolUse",
                            }
                        ),
                        cwd=tmp_dir,
                        log_path=env_log,
                        extra_args=bad_args,
                    )
                    self.assertEqual(proc.returncode, 0)
                    self.assertEqual(proc.stdout.strip(), "{}")
                    self.assertEqual(proc.stderr, "")
                    self.assertFalse(env_log.exists())

    def test_cli_help_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            env_log = tmp_dir / "env.jsonl"
            proc = _run_inspector(
                "",
                cwd=tmp_dir,
                log_path=env_log,
                extra_args=["--help"],
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("usage:", proc.stdout.lower())
            self.assertIn("--log-path", proc.stdout)
            self.assertEqual(proc.stderr, "")
            self.assertFalse(env_log.exists())

    def test_transcript_suffix_case_and_empty_and_null_byte(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            log_path = tmp_dir / "events.jsonl"
            upper_jsonl = tmp_dir / "transcript.JSONL"
            upper_jsonl.write_text("{}\n", encoding="utf-8")
            no_suffix = tmp_dir / "transcript"
            cases = [
                (str(upper_jsonl), "<other>", ".jsonl"),
                (str(no_suffix), "<other>", ""),
                ("bad\x00path.jsonl", None, None),
            ]
            for tp, expected_name, expected_suffix in cases:
                payload = json.dumps({"hookEventName": "PostToolUse", "transcriptPath": tp})
                proc = _run_inspector(payload, cwd=tmp_dir, log_path=log_path)
                self.assertEqual(proc.returncode, 0)
                self.assertEqual(proc.stdout.strip(), "{}")

            records = _read_jsonl(log_path)
            self.assertEqual(records[0]["metadata"]["transcriptPath"]["file_name"], "<other>")
            self.assertEqual(records[0]["metadata"]["transcriptPath"]["suffix"], ".jsonl")
            self.assertEqual(records[1]["metadata"]["transcriptPath"]["file_name"], "<other>")
            self.assertEqual(records[1]["metadata"]["transcriptPath"]["suffix"], "")
            self.assertFalse(records[2]["metadata"]["transcriptPath"]["exists"])


if __name__ == "__main__":
    unittest.main()
