"""Command-line interface for ContextOS single-session transcript reporting.

This CLI uses normal non-zero exit codes for errors (separate from the
fail-open hook inspector). In ``--json`` mode, stdout contains strictly valid
machine-readable JSON with no decorative output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from contextos.analyzer import CACHE_MODES, CacheMode, SessionReport, analyze_transcript
from contextos.reader import TranscriptReadError


def _fmt_int(value: int | None) -> str:
    return "unavailable" if value is None else f"{value}"


def _fmt_pct(value: float | None) -> str:
    return "unavailable" if value is None else f"{value:.2f}%"


def format_text_report(report: SessionReport) -> str:
    """Format a SessionReport for readable terminal output without raw content."""
    t = report.tokens
    lines: list[str] = [
        f"ContextOS Session Report (schema v{report.schema_version}, pkg v{report.package_version})",
        f"Source format: {report.source_format} | File: {report.source_file_name} | "
        f"Status: {report.analysis_status.upper()}",
        "=" * 72,
    ]
    if report.analysis_status == "empty":
        lines.extend(["", "WARNING: Transcript file is empty (0 records)."])
    elif report.analysis_status == "malformed":
        lines.extend(
            ["", "WARNING: No valid JSON object records could be parsed (malformed transcript)."]
        )
    elif report.analysis_status == "unsupported_format":
        lines.extend(
            [
                "",
                "WARNING [UNSUPPORTED FORMAT]: Valid JSON objects were found, but zero "
                "recognized Antigravity transcript records were present. Activity counts "
                "below should not be interpreted as confirmed zero activity.",
            ]
        )
    elif report.analysis_status == "partial_analysis":
        lines.extend(
            [
                "",
                "WARNING [PARTIAL ANALYSIS]: Transcript contains unsupported or malformed "
                "records alongside recognized records. Known results are preserved.",
            ]
        )
    lines.extend(
        [
            "",
            "Records [RECORDED]:",
            f"  Total records (non-empty):    {report.total_records}",
            f"  Valid JSON object records:    {report.valid_records}",
            f"  Recognized records:           {report.recognized_records}",
            f"  Unrecognized records:         {report.unrecognized_records} "
            f"(unknown_type={report.unknown_record_type_count}, "
            f"unknown_source={report.unknown_record_source_count})",
            f"  Invalid records:              {report.invalid_records}",
            f"  Empty lines skipped:          {report.empty_lines}",
            f"  Malformed JSON lines:         {report.malformed_json_count}",
            f"  Incomplete final records:     {report.incomplete_final_record_count}",
            f"  Unsupported root types:       {report.unsupported_root_type_count}",
            f"  UTF-8 decode errors:          {report.decode_error_count}",
            f"  Exact duplicates skipped:     {report.exact_duplicates_skipped}",
            f"  Conflicting duplicates:       {report.conflicting_duplicates}",
            f"  Step-index collisions:        {report.step_index_collisions}",
            f"  Without reliable identity:    {report.records_without_reliable_id}",
            "",
            "Transcript Truncation Metadata [RECORDED] (separate from diagnostic list cap):",
            f"  Truncated records:            {report.transcript_truncated_records}",
            f"  Explicitly untruncated:       {report.transcript_explicitly_untruncated_records}",
            f"  Unknown completeness:         {report.transcript_truncation_unknown_records}",
            f"  Invalid truncation metadata:  {report.transcript_truncation_invalid_metadata_records}",
        ]
    )
    if report.transcript_truncated_field_counts:
        tf_parts = ", ".join(
            f"{name}={count}" for name, count in report.transcript_truncated_field_counts.items()
        )
        lines.append(f"  Truncated field counts:       {tf_parts}")
    if report.tool_activity_may_be_incomplete:
        lines.append(
            "  WARNING [TRUNCATED]: tool_calls appears in truncated_fields; tool activity, "
            "command counts, and file modification request counts may be incomplete."
        )
    if report.analysis_status == "unsupported_format":
        lines.extend(
            [
                "",
                "Session Overview [UNAVAILABLE]: unsupported transcript format.",
                "Operations [UNAVAILABLE]: unsupported transcript format "
                "(counts are not confirmed zeros).",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "Session Overview [RECORDED]:",
                f"  Start (UTC):                  {report.session_start_utc or 'unavailable'}",
                f"  End (UTC):                    {report.session_end_utc or 'unavailable'}",
                f"  User requests:                {report.user_requests}",
                f"  Model invocations:            {t.model_invocations}",
            ]
        )
        if report.models:
            model_parts = ", ".join(f"{name}={count}" for name, count in report.models.items())
            lines.append(f"  Models:                       {model_parts}")
        else:
            lines.append("  Models:                       unavailable")
        if report.rejected_model_name_count:
            lines.append(f"  Rejected model names:         {report.rejected_model_name_count}")

        lines.extend(
            [
                "",
                "Operations (Requests != Verified Outcomes):",
                f"  File-read requests [REC]:     {report.file_read_requests}",
                f"  File-mod requests [REC]:      {report.file_modification_requests} "
                "(not independently verified)",
                f"  Command requests [REC]:       {report.command_execution_requests}",
                f"  Other tool requests [REC]:    {report.other_tool_requests}",
                f"  Observed cmd results [REC]:   {report.observed_command_results}",
                f"  Exit code 0 [REC]:            {report.observed_exit_code_zero}",
                f"  Exit code non-zero [REC]:     {report.observed_exit_code_nonzero}",
                f"  Unconfirmed exit codes:       {report.unconfirmed_exit_code_observations} "
                "(unsupported record type/source)",
                f"  Cmd results paired (turn) [INF]: {report.command_results_paired_turn_based} "
                "(turn-based inference)",
                f"  Cmd results unknown [UNAV]:   {report.command_results_association_unknown}",
                f"  Cmd requests w/o result:      {report.command_requests_without_observed_result}",
            ]
        )
        if report.tool_calls_requested:
            tc_parts = ", ".join(
                f"{name}={count}" for name, count in report.tool_calls_requested.items()
            )
            lines.append(f"  Requested tools [REC]:        {tc_parts}")
        if report.observed_exit_code_counts:
            ec_parts = ", ".join(
                f"{code}={count}" for code, count in sorted(report.observed_exit_code_counts.items())
            )
            lines.append(f"  Exit codes [REC]:             {ec_parts}")
        if report.rejected_tool_name_count:
            lines.append(f"  Rejected tool names:          {report.rejected_tool_name_count}")

        if report.last_recorded_operation is not None:
            lo = report.last_recorded_operation
            lines.append(
                "  Last recorded op [REC]:       "
                f"line={lo.line_number} step={lo.step_index} type={lo.record_type} "
                f"status={lo.status} at={lo.created_at or 'unavailable'}"
            )
        else:
            lines.append("  Last recorded op [UNAV]:      none")

    lines.extend(
        [
            "",
            f"Token Accounting [{t.coverage_status.upper()}] "
            f"(cache mode: {t.cache_mode} [{t.cache_semantics_status.upper()}]):",
            f"  Accounting basis:             {t.cache_accounting_basis}",
            f"  Invocations w/ any usage:     {t.invocations_with_any_usage} / {t.model_invocations}",
            f"  Invocations complete (3/3):   {t.invocations_with_complete_usage}",
            f"  Invocations partial (1-2/3):  {t.invocations_with_partial_usage}",
            f"  Invocations missing (0/3):    {t.invocations_without_usage}",
            f"  Invocations invalid usage:    {t.invocations_with_invalid_usage} "
            f"(in={t.invalid_input_fields}, cache={t.invalid_cache_read_fields}, "
            f"out={t.invalid_output_fields})",
            f"  Measurement coverage [CALC]:  {_fmt_pct(t.measurement_coverage_pct)}",
            f"  Complete coverage [CALC]:     {_fmt_pct(t.complete_coverage_pct)}",
            f"  Input coverage [CALC]:        {_fmt_pct(t.input_coverage_pct)}",
            f"  Cache coverage [CALC]:        {_fmt_pct(t.cache_read_coverage_pct)}",
            f"  Output coverage [CALC]:       {_fmt_pct(t.output_coverage_pct)}",
            f"  Known input tokens [REC]:     {_fmt_int(t.known_input_tokens)} "
            f"(from {t.input_reporting_invocations} inv)",
            f"  Known cache reads [REC]:      {_fmt_int(t.known_cache_read_tokens)} "
            f"(from {t.cache_read_reporting_invocations} inv)",
            f"  Known output tokens [REC]:    {_fmt_int(t.known_output_tokens)} "
            f"(from {t.output_reporting_invocations} inv)",
            f"  Known combined input [{t.cache_semantics_status.upper()}]: "
            f"{_fmt_int(t.known_combined_input_tokens)} "
            f"(from {t.compatible_combined_input_invocations} compatible inv)",
            f"  Known processed [{t.cache_semantics_status.upper()}]:      "
            f"{_fmt_int(t.known_processed_tokens)} "
            f"(from {t.compatible_processed_invocations} compatible inv)",
            f"  Cache-hit ratio [{t.cache_semantics_status.upper()}]:        "
            f"{_fmt_pct(t.cache_hit_ratio_pct)} "
            f"(from {t.cache_hit_ratio_compatible_invocations} compatible inv)",
            f"  Inconsistent cache records:   {t.inconsistent_cache_records}",
            f"  Informational cache notes:    {t.informational_cache_observations} "
            "(retained in cache-hit calc)",
        ]
    )

    if t.coverage_status == "partial":
        lines.append("  NOTE [PARTIAL]: Measurement coverage is incomplete (<100%).")
    elif t.coverage_status == "unavailable":
        lines.append("  NOTE [UNAVAILABLE]: No usable token usage metadata available.")
    if report.has_inconsistencies:
        lines.append(
            "  NOTE [INCONSISTENT]: Inconsistencies or malformed records detected; "
            "see diagnostics below."
        )

    if report.diagnostics:
        lines.extend(["", f"Diagnostics ({report.diagnostic_count} total):"])
        for entry in report.diagnostics:
            step_part = f" step={entry.step_index}" if entry.step_index is not None else ""
            first_part = (
                f" first_line={entry.first_line_number}"
                if entry.first_line_number is not None
                else ""
            )
            detail_part = f" ({entry.detail})" if entry.detail else ""
            lines.append(
                f"  - line={entry.line_number}{step_part}{first_part} "
                f"kind={entry.kind}{detail_part}"
            )
        if report.diagnostics_truncated:
            lines.append(
                f"  ... diagnostic list display truncated at {len(report.diagnostics)} entries "
                "(separate from transcript content truncation)."
            )

    lines.extend(
        [
            "",
            "Notes:",
            "  - Costs, savings, quotas, and context-window occupancy are NOT computed.",
            "  - Windows PowerShell 5.1 may collapse non-zero native exit codes to 1.",
            "  - Prose mentions of errors/failures are never counted as test failures.",
        ]
    )
    return "\n".join(lines) + "\n"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contextos",
        description="Local, read-only Antigravity session transcript analyzer.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    report_parser = subparsers.add_parser(
        "report",
        help="Analyze a single explicitly supplied JSONL transcript file.",
    )
    report_parser.add_argument(
        "--transcript",
        type=Path,
        required=True,
        help="Explicit path to one JSONL transcript file.",
    )
    report_parser.add_argument(
        "--json",
        action="store_true",
        help="Emit strictly valid machine-readable JSON only.",
    )
    report_parser.add_argument(
        "--cache-mode",
        choices=CACHE_MODES,
        default="antigravity-exclusive",
        help=(
            "Cache accounting convention "
            "(default: antigravity-exclusive, experimentally inferred)."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "report":
        cache_mode: CacheMode = args.cache_mode
        try:
            report = analyze_transcript(args.transcript, cache_mode=cache_mode)
        except TranscriptReadError as exc:
            sys.stderr.write(f"error: {exc}\n")
            return 1

        if args.json:
            sys.stdout.write(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n")
        else:
            sys.stdout.write(format_text_report(report))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
