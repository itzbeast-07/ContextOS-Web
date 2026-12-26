"""Automated unittest suite for contextos.analyzer."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from contextos.analyzer import SCHEMA_VERSION, analyze_transcript  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_transcript.jsonl"


def _write_jsonl(path: Path, records: list[dict[str, object] | str]) -> Path:
    lines = [r if isinstance(r, str) else json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class TestSessionAnalyzer(unittest.TestCase):
    def test_reference_synthetic_fixture(self) -> None:
        report = analyze_transcript(FIXTURE, cache_mode="antigravity-exclusive")
        self.assertEqual(report.schema_version, SCHEMA_VERSION)
        self.assertEqual(report.source_format, "antigravity-jsonl")
        self.assertEqual(report.total_records, 5)
        self.assertEqual(report.valid_records, 5)
        self.assertEqual(report.invalid_records, 0)
        self.assertEqual(report.user_requests, 1)

        t = report.tokens
        self.assertEqual(t.model_invocations, 3)
        self.assertEqual(t.invocations_with_any_usage, 2)
        self.assertEqual(t.invocations_with_complete_usage, 2)
        self.assertEqual(t.invocations_with_partial_usage, 0)
        self.assertEqual(t.invocations_without_usage, 1)
        self.assertEqual(t.invocations_with_invalid_usage, 0)
        self.assertEqual(t.known_input_tokens, 1250)
        self.assertEqual(t.known_cache_read_tokens, 1000)
        self.assertEqual(t.known_output_tokens, 165)
        self.assertEqual(t.measurement_coverage_pct, 66.67)
        self.assertEqual(t.input_coverage_pct, 66.67)
        self.assertEqual(t.cache_read_coverage_pct, 66.67)
        self.assertEqual(t.output_coverage_pct, 66.67)
        self.assertEqual(t.coverage_status, "partial")
        self.assertEqual(t.cache_mode, "antigravity-exclusive")
        self.assertEqual(t.cache_semantics_status, "inferred")
        self.assertEqual(t.known_combined_input_tokens, 2250)
        self.assertEqual(t.known_processed_tokens, 2415)
        self.assertEqual(t.cache_hit_ratio_pct, 44.44)
        self.assertEqual(report.command_results_paired_turn_based, 1)
        self.assertEqual(report.command_results_association_unknown, 0)
        self.assertEqual(report.observed_exit_code_zero, 1)
        self.assertEqual(report.analysis_status, "ok")

    def test_empty_transcript_no_division_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            p.write_text("", encoding="utf-8")
            report = analyze_transcript(p)
            self.assertEqual(report.total_records, 0)
            self.assertEqual(report.tokens.model_invocations, 0)
            self.assertIsNone(report.tokens.measurement_coverage_pct)
            self.assertIsNone(report.tokens.known_input_tokens)
            self.assertIsNone(report.tokens.known_combined_input_tokens)
            self.assertIsNone(report.tokens.cache_hit_ratio_pct)
            self.assertEqual(report.tokens.coverage_status, "unavailable")

    def test_explicit_zero_tokens_distinct_from_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 0,
                        "cache_read_tokens": 0,
                        "output_tokens": 0,
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                    },
                ],
            )
            report = analyze_transcript(p, cache_mode="antigravity-exclusive")
            t = report.tokens
            self.assertEqual(t.invocations_with_complete_usage, 1)
            self.assertEqual(t.invocations_without_usage, 1)
            self.assertEqual(t.known_input_tokens, 0)
            self.assertEqual(t.known_cache_read_tokens, 0)
            self.assertEqual(t.known_output_tokens, 0)
            self.assertEqual(t.known_combined_input_tokens, 0)
            self.assertEqual(t.known_processed_tokens, 0)
            self.assertIsNone(t.cache_hit_ratio_pct)  # 0 / 0 is undefined.

    def test_invalid_token_values_flagged_without_discarding_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": -10,
                        "cache_read_tokens": 0,
                        "output_tokens": 5,
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": True,
                        "output_tokens": 5,
                    },
                    {
                        "step_index": 3,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 100,
                        "cache_read_tokens": 0,
                        "output_tokens": 20,
                    },
                ],
            )
            report = analyze_transcript(p)
            t = report.tokens
            self.assertEqual(t.model_invocations, 3)
            self.assertEqual(t.invocations_with_invalid_usage, 2)
            self.assertEqual(t.invalid_input_fields, 2)
            self.assertEqual(t.invalid_cache_read_fields, 0)
            self.assertEqual(t.invalid_output_fields, 0)
            # Valid fields from partially invalid invocations are preserved!
            self.assertEqual(t.invocations_with_complete_usage, 1)
            self.assertEqual(t.invocations_with_partial_usage, 2)
            self.assertEqual(t.invocations_with_any_usage, 3)
            self.assertEqual(t.known_input_tokens, 100)
            self.assertEqual(t.known_cache_read_tokens, 0)
            self.assertEqual(t.known_output_tokens, 30)
            # Only invocation 3 has all required fields for combined totals.
            self.assertEqual(t.compatible_combined_input_invocations, 1)
            self.assertEqual(t.known_combined_input_tokens, 100)
            self.assertEqual(t.compatible_processed_invocations, 1)
            self.assertEqual(t.known_processed_tokens, 120)
            self.assertTrue(t.has_inconsistencies)
            self.assertEqual(t.coverage_status, "partial")

    def test_exact_and_conflicting_duplicates_and_step_collisions(self) -> None:
        base_rec = {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "model": "model-a",
            "input_tokens": 100,
            "cache_read_tokens": 0,
            "output_tokens": 10,
        }
        conflict_rec = dict(base_rec, input_tokens=999)
        collision_rec = {
            "step_index": 1,
            "source": "MODEL",
            "type": "GENERIC",
            "exit_code": 0,
        }
        no_id_rec = {
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "input_tokens": 50,
            "cache_read_tokens": 0,
            "output_tokens": 5,
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [base_rec, base_rec, conflict_rec, collision_rec, no_id_rec, no_id_rec],
            )
            report = analyze_transcript(p)
            self.assertEqual(report.exact_duplicates_skipped, 1)
            self.assertEqual(report.conflicting_duplicates, 1)
            self.assertEqual(report.step_index_collisions, 1)
            # Records without reliable ID are NOT deduplicated against each other.
            self.assertEqual(report.records_without_reliable_id, 2)
            # First-record-wins: 100 (not 999) + 50 + 50 = 200
            self.assertEqual(report.tokens.known_input_tokens, 200)
            self.assertEqual(report.tokens.model_invocations, 3)
            self.assertTrue(report.has_inconsistencies)
            self.assertTrue(report.tokens.has_inconsistencies)
            kinds = [d.kind for d in report.diagnostics]
            self.assertIn("conflicting_duplicate", kinds)
            self.assertIn("step_index_collision", kinds)

    def test_multiple_models_and_partial_coverage_compatible_totals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "model": "model-a",
                        "input_tokens": 100,
                        "cache_read_tokens": 50,
                        "output_tokens": 20,
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "model": "model-b",
                        "input_tokens": 200,
                        # cache_read_tokens and output_tokens missing!
                    },
                ],
            )
            report = analyze_transcript(p, cache_mode="antigravity-exclusive")
            self.assertEqual(report.models, {"model-a": 1, "model-b": 1})
            t = report.tokens
            self.assertEqual(t.invocations_with_complete_usage, 1)
            self.assertEqual(t.invocations_with_partial_usage, 1)
            self.assertEqual(t.input_coverage_pct, 100.0)
            self.assertEqual(t.cache_read_coverage_pct, 50.0)
            self.assertEqual(t.output_coverage_pct, 50.0)
            # Raw totals preserve everything known:
            self.assertEqual(t.known_input_tokens, 300)
            self.assertEqual(t.known_cache_read_tokens, 50)
            self.assertEqual(t.known_output_tokens, 20)
            # Combined totals use ONLY compatible records (invocation 1 only!):
            self.assertEqual(t.compatible_combined_input_invocations, 1)
            self.assertEqual(t.known_combined_input_tokens, 150)
            self.assertEqual(t.compatible_processed_invocations, 1)
            self.assertEqual(t.known_processed_tokens, 170)

    def test_inconsistent_cache_counts_inclusive_and_exclusive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_inc = _write_jsonl(
                Path(tmp) / "inclusive.jsonl",
                [
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 100,
                        "cache_read_tokens": 500,
                        "output_tokens": 10,
                    }
                ],
            )
            r_inc = analyze_transcript(p_inc, cache_mode="inclusive")
            self.assertEqual(r_inc.tokens.inconsistent_cache_records, 1)
            self.assertTrue(r_inc.tokens.has_inconsistencies)
            # Original raw values are preserved intact.
            self.assertEqual(r_inc.tokens.known_input_tokens, 100)
            self.assertEqual(r_inc.tokens.known_cache_read_tokens, 500)
            # Cache-hit ratio excludes inconsistent record rather than exceeding 100%.
            self.assertIsNone(r_inc.tokens.cache_hit_ratio_pct)

            p_exc = _write_jsonl(
                Path(tmp) / "exclusive.jsonl",
                [
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 100,
                        "cache_read_tokens": 0,
                        "output_tokens": 10,
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 50,
                        "cache_read_tokens": 900,
                        "output_tokens": 10,
                    },
                ],
            )
            r_exc = analyze_transcript(p_exc, cache_mode="antigravity-exclusive")
            # Informational only: NOT a mathematical inconsistency, NOT excluded!
            self.assertEqual(r_exc.tokens.inconsistent_cache_records, 0)
            self.assertEqual(r_exc.tokens.informational_cache_observations, 1)
            self.assertFalse(r_exc.tokens.has_inconsistencies)
            self.assertEqual(r_exc.tokens.known_cache_read_tokens, 900)
            self.assertEqual(r_exc.tokens.cache_hit_ratio_compatible_invocations, 2)
            self.assertIn("cache_exceeds_previous_prompt", [d.kind for d in r_exc.diagnostics])

    def test_cache_hit_ratio_retains_above_previous_prompt_repro(self) -> None:
        # Exact independent-review reproduction:
        # inv1: 23339/0/304 (eff=23339), inv2: 5751/23340/449 (eff=29091)
        # Aggregate ratio = 23340 / (23339 + 29091) = 44.52%
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 23339,
                        "cache_read_tokens": 0,
                        "output_tokens": 304,
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 5751,
                        "cache_read_tokens": 23340,
                        "output_tokens": 449,
                    },
                ],
            )
            report = analyze_transcript(p, cache_mode="antigravity-exclusive")
            t = report.tokens
            self.assertEqual(t.inconsistent_cache_records, 0)
            self.assertEqual(t.informational_cache_observations, 1)
            self.assertFalse(t.has_inconsistencies)
            self.assertEqual(t.cache_hit_ratio_compatible_invocations, 2)
            self.assertEqual(t.cache_hit_ratio_pct, 44.52)
            self.assertEqual(t.known_combined_input_tokens, 52430)
            self.assertEqual(t.known_processed_tokens, 53183)

    def test_transcript_truncation_metadata_distinct_from_diagnostic_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            records = [
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "truncated_fields": ["content"],
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "truncated_fields": [],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "GENERIC",
                    # truncated_fields absent -> unknown completeness
                },
                {
                    "step_index": 3,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "truncated_fields": "not-a-list-SECRET",
                },
                {
                    "step_index": 4,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "truncated_fields": ["PRIVATE_CUSTOM_FIELD"],
                },
            ]
            # Add enough truncated records to exceed MAX_DIAGNOSTICS (50).
            for s in range(5, 65):
                records.append(
                    {
                        "step_index": s,
                        "source": "MODEL",
                        "type": "GENERIC",
                        "truncated_fields": ["tool_calls"],
                    }
                )
            p = _write_jsonl(Path(tmp) / "transcript.jsonl", records)
            report = analyze_transcript(p)
            serialized = json.dumps(report.to_dict())
            self.assertNotIn("PRIVATE_CUSTOM_FIELD", serialized)
            self.assertNotIn("not-a-list-SECRET", serialized)
            self.assertEqual(report.transcript_truncated_records, 62)
            self.assertEqual(report.transcript_explicitly_untruncated_records, 1)
            self.assertEqual(report.transcript_truncation_unknown_records, 2)
            self.assertEqual(report.transcript_truncation_invalid_metadata_records, 1)
            self.assertEqual(
                report.transcript_truncated_field_counts,
                {"tool_calls": 60, "content": 1, "<other>": 1},
            )
            self.assertTrue(report.diagnostics_truncated)
            self.assertTrue(report.to_dict()["diagnostic_list_truncated"])
            self.assertIn(
                "transcript_content_truncated", [d.kind for d in report.diagnostics]
            )
            self.assertTrue(report.tool_activity_may_be_incomplete)
            trunc_json = report.to_dict()["records"]["transcript_truncation"]
            self.assertTrue(trunc_json["tool_calls_truncated"])
            self.assertIn("tool activity", trunc_json["warning"].lower())
            self.assertTrue(report.to_dict()["operations"]["tool_activity_may_be_incomplete"])

    def test_unsupported_format_distinguished_from_empty_and_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_empty = Path(tmp) / "empty.jsonl"
            p_empty.write_text("", encoding="utf-8")
            self.assertEqual(analyze_transcript(p_empty).analysis_status, "empty")

            p_malformed = Path(tmp) / "malformed.jsonl"
            p_malformed.write_text("{bad json\n", encoding="utf-8")
            self.assertEqual(analyze_transcript(p_malformed).analysis_status, "malformed")

            p_unsupported = _write_jsonl(
                Path(tmp) / "unsupported.jsonl",
                [
                    {"foo": "bar"},
                    {"type": "CUSTOM_EVENT", "source": "CUSTOM_SRC"},
                ],
            )
            r_unsup = analyze_transcript(p_unsupported)
            self.assertEqual(r_unsup.analysis_status, "unsupported_format")
            self.assertEqual(r_unsup.valid_records, 2)
            self.assertEqual(r_unsup.recognized_records, 0)
            self.assertEqual(r_unsup.unrecognized_records, 2)
            self.assertEqual(r_unsup.unknown_record_type_count, 2)
            self.assertEqual(r_unsup.unknown_record_source_count, 2)
            # Unknown values must not leak into JSON diagnostics.
            raw_json = json.dumps(r_unsup.to_dict())
            self.assertNotIn("CUSTOM_EVENT", raw_json)
            self.assertNotIn("CUSTOM_SRC", raw_json)

    def test_mixed_supported_and_unsupported_records_partial_analysis(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "mixed.jsonl",
                [
                    {
                        "step_index": 0,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                    },
                    {
                        "step_index": 1,
                        "source": "UNKNOWN_SRC",
                        "type": "PLANNER_RESPONSE",
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "UNKNOWN_TYPE",
                    },
                ],
            )
            report = analyze_transcript(p)
            self.assertEqual(report.analysis_status, "partial_analysis")
            self.assertEqual(report.recognized_records, 1)
            self.assertEqual(report.unrecognized_records, 2)
            self.assertEqual(report.unknown_record_type_count, 1)
            self.assertEqual(report.unknown_record_source_count, 1)
            self.assertEqual(report.user_requests, 1)

    def test_valid_records_following_extreme_malformed_records(self) -> None:
        # Use mocked parser errors so this test stays portable across Python builds
        # with different JSON recursion limits or integer digit thresholds.
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            line1 = b'{"step_index": 0, "placeholder": "value_error"}\n'
            line2 = b'{"step_index": 1, "placeholder": "recursion_error"}\n'
            valid_after = (
                json.dumps(
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "model": "synthetic-model",
                        "input_tokens": 100,
                        "cache_read_tokens": 0,
                        "output_tokens": 10,
                    }
                ).encode("utf-8")
                + b"\n"
            )
            p.write_bytes(line1 + line2 + valid_after)

            real_loads = json.loads
            calls = 0

            def flaky_loads(text: str) -> object:
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise ValueError("SECRET_VALUE_ERROR_MSG")
                if calls == 2:
                    raise RecursionError("SECRET_RECURSION_ERROR_MSG")
                return real_loads(text)

            with patch("contextos.reader.json.loads", side_effect=flaky_loads):
                report = analyze_transcript(p)

            self.assertEqual(report.analysis_status, "partial_analysis")
            self.assertEqual(report.malformed_json_count, 2)
            self.assertEqual(report.recognized_records, 1)
            self.assertEqual(report.tokens.known_input_tokens, 100)
            self.assertEqual(report.tokens.known_output_tokens, 10)
            serialized = json.dumps(report.to_dict())
            self.assertNotIn("SECRET_VALUE_ERROR_MSG", serialized)
            self.assertNotIn("SECRET_RECURSION_ERROR_MSG", serialized)

            # Real malformed-input integration check (no platform-specific threshold).
            p_real = Path(tmp) / "real_malformed.jsonl"
            p_real.write_bytes(b"{not-valid-json\n" + valid_after)
            real_report = analyze_transcript(p_real)
            self.assertEqual(real_report.analysis_status, "partial_analysis")
            self.assertEqual(real_report.malformed_json_count, 1)
            self.assertEqual(real_report.recognized_records, 1)
            self.assertEqual(real_report.tokens.known_input_tokens, 100)

    def test_execution_result_classification_restricts_record_type_and_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [
                    {
                        "step_index": 0,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "exit_code": 1,
                    },
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "exit_code": 0,
                        "tool_calls": [{"name": "run_command", "args": {}}],
                    },
                    {
                        "step_index": 2,
                        "source": "USER_EXPLICIT",
                        "type": "GENERIC",
                        "exit_code": 2,
                    },
                    {
                        "step_index": 3,
                        "source": "MODEL",
                        "type": "GENERIC",
                        "exit_code": 0,
                    },
                ],
            )
            report = analyze_transcript(p)
            # Only step 3 (GENERIC + MODEL) counts as an observed command result!
            self.assertEqual(report.observed_command_results, 1)
            self.assertEqual(report.observed_exit_code_zero, 1)
            self.assertEqual(report.observed_exit_code_nonzero, 0)
            self.assertEqual(report.observed_exit_code_counts, {"0": 1})
            # Steps 0, 1, 2 are tracked separately as unconfirmed observations.
            self.assertEqual(report.unconfirmed_exit_code_observations, 3)
            self.assertEqual(report.command_results_paired_turn_based, 1)
            self.assertTrue(report.has_inconsistencies)
            self.assertIn(
                "unconfirmed_exit_code_record", [d.kind for d in report.diagnostics]
            )

    def test_partially_invalid_token_fields_preserved_individually(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "transcript.jsonl",
                [
                    # Invalid output_tokens only (exact review reproduction)
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 23339,
                        "cache_read_tokens": 0,
                        "output_tokens": "invalid",
                    },
                    # Invalid input_tokens only
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": -5,
                        "cache_read_tokens": 100,
                        "output_tokens": 50,
                    },
                    # Invalid cache_read_tokens only
                    {
                        "step_index": 3,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 1000,
                        "cache_read_tokens": False,
                        "output_tokens": 25,
                    },
                ],
            )
            report = analyze_transcript(p, cache_mode="antigravity-exclusive")
            t = report.tokens
            self.assertEqual(t.model_invocations, 3)
            self.assertEqual(t.invocations_with_invalid_usage, 3)
            self.assertEqual(t.invalid_input_fields, 1)
            self.assertEqual(t.invalid_cache_read_fields, 1)
            self.assertEqual(t.invalid_output_fields, 1)
            # Valid fields preserved across all 3 invocations; invalid fields excluded (not 0).
            self.assertEqual(t.input_reporting_invocations, 2)
            self.assertEqual(t.known_input_tokens, 24339)
            self.assertEqual(t.cache_read_reporting_invocations, 2)
            self.assertEqual(t.known_cache_read_tokens, 100)
            self.assertEqual(t.output_reporting_invocations, 2)
            self.assertEqual(t.known_output_tokens, 75)
            # Only step 1 has both valid input_tokens and cache_read_tokens -> combined input = 23339.
            self.assertEqual(t.compatible_combined_input_invocations, 1)
            self.assertEqual(t.known_combined_input_tokens, 23339)
            # None of the 3 has all 3 valid fields -> processed tokens unavailable!
            self.assertEqual(t.compatible_processed_invocations, 0)
            self.assertIsNone(t.known_processed_tokens)
            self.assertEqual(t.invocations_with_partial_usage, 3)
            self.assertEqual(t.invocations_without_usage, 0)
            self.assertTrue(t.has_inconsistencies)

    def test_unknown_cache_mode_withholds_combined_metrics(self) -> None:
        report = analyze_transcript(FIXTURE, cache_mode="unknown")
        self.assertEqual(report.tokens.cache_mode, "unknown")
        self.assertEqual(report.tokens.cache_semantics_status, "unavailable")
        self.assertIsNone(report.tokens.known_combined_input_tokens)
        self.assertIsNone(report.tokens.known_processed_tokens)
        self.assertIsNone(report.tokens.cache_hit_ratio_pct)
        # Raw counts are still reported.
        self.assertEqual(report.tokens.known_input_tokens, 1250)

    def test_sensitive_data_excluded_and_prose_errors_ignored(self) -> None:
        secret = "sk-synthetic11112222333344445555"
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_jsonl(
                Path(tmp) / "custom_secret_filename.jsonl",
                [
                    {
                        "step_index": 0,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "content": f"PRIVATE_PROMPT {secret} AssertionError FAILED",
                    },
                    {
                        "step_index": 1,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "model": "C:/Users/PRIVATE_USER/model",
                        "tool_calls": [
                            {"name": "email=PRIVATE_TOOL", "args": {"CommandLine": secret}},
                            {"name": "edit_file", "args": {"Path": "C:/secret/file.py"}},
                            {"name": "run_command", "args": {"CommandLine": f"echo {secret}"}},
                            {"name": "run_command", "args": {"CommandLine": "dir"}},
                        ],
                    },
                    {
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "GENERIC",
                        "exit_code": 0,
                        "content": "AssertionError: mentioned in prose only",
                    },
                ],
            )
            report = analyze_transcript(p)
            serialized = json.dumps(report.to_dict())
            for forbidden in (
                secret,
                "PRIVATE_PROMPT",
                "PRIVATE_USER",
                "PRIVATE_TOOL",
                "custom_secret_filename",
                "C:/secret",
                "AssertionError",
            ):
                self.assertNotIn(forbidden, serialized)

            self.assertEqual(report.rejected_model_name_count, 1)
            self.assertEqual(report.rejected_tool_name_count, 1)
            self.assertEqual(report.file_modification_requests, 1)
            # Prose AssertionError is NOT counted as a failed exit code.
            self.assertEqual(report.observed_exit_code_zero, 1)
            self.assertEqual(report.observed_exit_code_nonzero, 0)
            # Multi-command turn with 1 result -> association explicitly unknown!
            self.assertEqual(report.command_results_paired_turn_based, 0)
            self.assertEqual(report.command_results_association_unknown, 1)
            self.assertEqual(report.command_requests_without_observed_result, 1)

    def test_large_synthetic_transcript_streaming_and_metrics(self) -> None:
        num_turns = 4000  # 12,000 records total (3 per turn)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            with p.open("w", encoding="utf-8") as handle:
                step = 0
                for i in range(num_turns):
                    handle.write(
                        json.dumps(
                            {
                                "step_index": step,
                                "source": "USER_EXPLICIT",
                                "type": "USER_INPUT",
                                "created_at": "2026-01-01T00:00:00Z",
                                "content": "x" * 120,
                            }
                        )
                        + "\n"
                    )
                    handle.write(
                        json.dumps(
                            {
                                "step_index": step + 1,
                                "source": "MODEL",
                                "type": "PLANNER_RESPONSE",
                                "created_at": "2026-01-01T00:00:01Z",
                                "model": "synthetic-model",
                                "input_tokens": 100,
                                "cache_read_tokens": i,
                                "output_tokens": 10,
                                "tool_calls": [{"name": "run_command", "args": {}}],
                            }
                        )
                        + "\n"
                    )
                    handle.write(
                        json.dumps(
                            {
                                "step_index": step + 2,
                                "source": "MODEL",
                                "type": "GENERIC",
                                "created_at": "2026-01-01T00:00:02Z",
                                "exit_code": 0,
                                "content": "ok",
                            }
                        )
                        + "\n"
                    )
                    step += 3

            tracemalloc.start()
            t0 = time.perf_counter()
            report = analyze_transcript(p)
            elapsed = time.perf_counter() - t0
            _, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            self.assertEqual(report.total_records, num_turns * 3)
            self.assertEqual(report.tokens.model_invocations, num_turns)
            self.assertEqual(report.tokens.known_input_tokens, num_turns * 100)
            self.assertEqual(report.tokens.known_output_tokens, num_turns * 10)
            self.assertGreater(elapsed, 0.0)
            self.assertGreater(peak_bytes, 0)


if __name__ == "__main__":
    unittest.main()
