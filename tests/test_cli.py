"""Automated unittest suite for contextos.cli."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_transcript.jsonl"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    return subprocess.run(
        [sys.executable, "-m", "contextos.cli", *args],
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )


class TestContextOSCLI(unittest.TestCase):
    def test_report_text_output_on_fixture(self) -> None:
        proc = _run_cli("report", "--transcript", str(FIXTURE))
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        out = proc.stdout
        self.assertIn("Total records (non-empty):    5", out)
        self.assertIn("Model invocations:            3", out)
        self.assertIn("Invocations w/ any usage:     2 / 3", out)
        self.assertIn("Known input tokens [REC]:     1250", out)
        self.assertIn("Known cache reads [REC]:      1000", out)
        self.assertIn("Known output tokens [REC]:    165", out)
        self.assertIn("66.67%", out)
        self.assertIn("2250", out)
        self.assertIn("2415", out)
        self.assertIn("antigravity-exclusive", out)
        self.assertIn("NOTE [PARTIAL]", out)
        self.assertIn("Transcript Truncation Metadata", out)
        self.assertIn("Unconfirmed exit codes:", out)
        self.assertIn("Informational cache notes:", out)
        self.assertIn("Cmd results paired (turn) [INF]:", out)
        self.assertIn("turn-based inference", out)
        self.assertNotIn("unambiguous", out.lower())
        self.assertNotIn("Run a synthetic check", out)

    def test_report_json_output_is_strictly_valid(self) -> None:
        proc = _run_cli("report", "--transcript", str(FIXTURE), "--json")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stderr, "")
        data = json.loads(proc.stdout)
        self.assertEqual(data["schema_version"], "1.0")
        self.assertEqual(data["package_version"], "0.1.0")
        self.assertEqual(data["source_format"], "antigravity-jsonl")
        self.assertEqual(data["records"]["total"], 5)
        self.assertEqual(data["tokens"]["model_invocations"], 3)
        self.assertEqual(data["tokens"]["invocations_with_any_usage"], 2)
        self.assertEqual(data["tokens"]["known_input_tokens"], 1250)
        self.assertEqual(data["tokens"]["known_cache_read_tokens"], 1000)
        self.assertEqual(data["tokens"]["known_output_tokens"], 165)
        self.assertEqual(data["tokens"]["measurement_coverage_pct"], 66.67)
        self.assertEqual(data["tokens"]["known_combined_input_tokens"], 2250)
        self.assertEqual(data["tokens"]["known_processed_tokens"], 2415)
        self.assertEqual(data["transparency"]["measurement_completeness"], "partial")
        self.assertEqual(data["tokens"]["cache_mode"], "antigravity-exclusive")
        self.assertIn("experimentally inferred", data["tokens"]["cache_accounting_basis"])
        self.assertIn("transcript_truncation", data["records"])
        self.assertEqual(data["records"]["transcript_truncation"]["truncated_records"], 0)
        self.assertEqual(
            data["records"]["transcript_truncation"]["unknown_completeness_records"], 5
        )
        self.assertIn("diagnostic_list_truncated", data)
        self.assertEqual(data["operations"]["unconfirmed_exit_code_observations"], 0)
        self.assertEqual(data["tokens"]["informational_cache_observations"], 0)
        self.assertEqual(data["tokens"]["invalid_output_fields"], 0)
        self.assertEqual(data["analysis_status"], "ok")
        self.assertEqual(data["operations"]["command_results_paired_turn_based"], 1)
        self.assertNotIn("command_results_paired_unambiguously", data["operations"])
        self.assertIn("turn boundaries", data["operations"]["command_results_association_note"])

    def test_unsupported_format_cli_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "other.jsonl"
            p.write_text('{"custom": 1}\n', encoding="utf-8")
            proc_txt = _run_cli("report", "--transcript", str(p))
            self.assertEqual(proc_txt.returncode, 0)
            self.assertIn("UNSUPPORTED FORMAT", proc_txt.stdout)
            self.assertIn("not confirmed zeros", proc_txt.stdout)

            proc_json = _run_cli("report", "--transcript", str(p), "--json")
            self.assertEqual(proc_json.returncode, 0)
            data = json.loads(proc_json.stdout)
            self.assertEqual(data["analysis_status"], "unsupported_format")
            self.assertEqual(data["records"]["recognized"], 0)
            self.assertEqual(data["records"]["unrecognized"], 1)

    def test_truncated_tool_calls_warning_in_cli_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            rec = {
                "step_index": 0,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "truncated_fields": ["tool_calls"],
            }
            p.write_text(json.dumps(rec) + "\n", encoding="utf-8")
            proc_txt = _run_cli("report", "--transcript", str(p))
            self.assertEqual(proc_txt.returncode, 0)
            self.assertIn("WARNING [TRUNCATED]", proc_txt.stdout)
            self.assertIn("tool activity", proc_txt.stdout.lower())

            proc_json = _run_cli("report", "--transcript", str(p), "--json")
            self.assertEqual(proc_json.returncode, 0)
            data = json.loads(proc_json.stdout)
            self.assertTrue(data["records"]["transcript_truncation"]["tool_calls_truncated"])
            self.assertTrue(data["operations"]["tool_activity_may_be_incomplete"])

    def test_report_cache_mode_flag(self) -> None:
        proc = _run_cli(
            "report", "--transcript", str(FIXTURE), "--cache-mode", "unknown", "--json"
        )
        self.assertEqual(proc.returncode, 0)
        data = json.loads(proc.stdout)
        self.assertEqual(data["tokens"]["cache_mode"], "unknown")
        self.assertIsNone(data["tokens"]["known_combined_input_tokens"])
        self.assertIsNone(data["tokens"]["known_processed_tokens"])

    def test_missing_transcript_returns_exit_1_without_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "private_dir" / "secret.jsonl"
            proc = _run_cli("report", "--transcript", str(missing))
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr.lower())
            self.assertNotIn("private_dir", proc.stderr)
            self.assertNotIn("secret.jsonl", proc.stderr)

    def test_invalid_cli_arguments_return_exit_2(self) -> None:
        proc = _run_cli("report")
        self.assertEqual(proc.returncode, 2)
        self.assertNotEqual(proc.stderr, "")


if __name__ == "__main__":
    unittest.main()
