"""Single-pass streaming session analyzer for Antigravity JSONL transcripts.

Privacy & memory notes:
- Never persists raw user prompts, command strings, tool outputs, file contents,
  credentials, or absolute machine paths in reports or diagnostic messages.
- Duplicate and step-index collision detection maintains SHA-256 identity maps
  requiring O(u) auxiliary memory, where u is the number of unique record
  identities. The analyzer is NOT constant-memory.
- Never invents monetary costs, savings, quota usage, or context-window occupancy.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from contextos.reader import iter_transcript_records
from contextos.token_usage import TokenUsage

PACKAGE_VERSION = "0.1.0"
SCHEMA_VERSION = "1.0"
SOURCE_FORMAT = "antigravity-jsonl"

CacheMode = Literal["antigravity-exclusive", "inclusive", "unknown"]
CACHE_MODES: tuple[CacheMode, ...] = ("antigravity-exclusive", "inclusive", "unknown")

KNOWN_RECORD_TYPES = frozenset({"USER_INPUT", "PLANNER_RESPONSE", "GENERIC"})
KNOWN_SOURCES = frozenset({"USER_EXPLICIT", "MODEL", "SYSTEM", "TOOL"})
KNOWN_STATUSES = frozenset({"DONE", "PENDING", "RUNNING", "FAILED", "CANCELLED", "ERROR"})
KNOWN_TRANSCRIPT_NAMES = frozenset({"transcript.jsonl", "transcript_full.jsonl"})
KNOWN_TRUNCATED_FIELDS = frozenset({"content", "tool_calls", "thinking"})

SUPPORTED_EXECUTION_RESULT_TYPES = frozenset({"GENERIC"})
SUPPORTED_EXECUTION_RESULT_SOURCES = frozenset({"MODEL", "TOOL"})

FILE_READ_TOOLS = frozenset({"read_file", "view_file", "view_file_outline", "view_code_item"})
FILE_MODIFY_TOOLS = frozenset(
    {"write_file", "edit_file", "replace_file_content", "multi_replace_file_content"}
)
COMMAND_TOOLS = frozenset({"run_command"})

MODEL_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
TOOL_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,79}")
ISO_TIMESTAMP_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})"
)
SECRET_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|"
    r"Bearer\s+[A-Za-z0-9._-]{12,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+KEY-----)",
    re.IGNORECASE,
)

MAX_DIAGNOSTICS = 50


def _is_real_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_identifier(value: Any, pattern: re.Pattern[str]) -> str | None:
    """Validate a model or tool name; return None if unsafe or malformed."""
    if not isinstance(value, str) or not value or len(value) > 80:
        return None
    if SECRET_PATTERN.search(value):
        return None
    if "/" in value or "\\" in value or ":" in value or ".." in value:
        return None
    if pattern.fullmatch(value) is None:
        return None
    return value


def _validate_enum(value: Any, allowed: frozenset[str], fallback: str = "<other>") -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value if value in allowed else fallback


def _validate_timestamp(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value if ISO_TIMESTAMP_PATTERN.fullmatch(value) is not None else None


def _sanitize_file_name(path: Path) -> str:
    """Avoid leaking arbitrary local filenames/paths into reports."""
    if path.name in KNOWN_TRANSCRIPT_NAMES:
        return path.name
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        return "<transcript>.jsonl"
    return "<transcript>"


def _canonical_fingerprint(record: dict[str, Any]) -> str | None:
    """Compute a stable SHA-256 hex fingerprint without storing raw payloads.

    Returns None if canonical serialization fails (e.g., excessive nesting depth).
    """
    try:
        canonical = json.dumps(
            record,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )
    except (RecursionError, ValueError, TypeError):
        return None
    return hashlib.sha256(canonical.encode("utf-8", errors="replace")).hexdigest()


def _pct(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round((numerator * 100.0) / denominator, 2)


def _validate_single_token_field(field_name: str, raw_value: Any) -> tuple[int | None, bool]:
    """Validate one raw token field using TokenUsage's strict validation.

    Returns ``(validated_value, is_invalid)``. Missing (``None``) returns
    ``(None, False)``; invalid values return ``(None, True)`` without coercing
    to zero.
    """
    if raw_value is None:
        return None, False
    try:
        validated = TokenUsage(**{field_name: raw_value})
    except (TypeError, ValueError):
        return None, True
    return getattr(validated, field_name), False


def _cache_mode_metadata(cache_mode: CacheMode) -> tuple[bool | None, str, str]:
    """Return (input_includes_cache, accounting_basis, provenance_status)."""
    if cache_mode == "antigravity-exclusive":
        return (
            False,
            "Antigravity transcript input_tokens excludes cache_read_tokens "
            "(provider-specific, experimentally inferred from M0.1).",
            "inferred",
        )
    if cache_mode == "inclusive":
        return (
            True,
            "Explicitly selected inclusive mode: input_tokens already includes "
            "cache_read_tokens.",
            "inferred",
        )
    return (
        None,
        "Cache inclusion semantics unspecified; combined input, processed totals, "
        "and cache-hit ratio are intentionally withheld.",
        "unavailable",
    )


@dataclass(frozen=True, slots=True)
class DiagnosticEntry:
    """Sanitized line-level diagnostic entry (never contains raw values)."""

    line_number: int
    kind: str
    step_index: int | None = None
    first_line_number: int | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_number": self.line_number,
            "kind": self.kind,
            "step_index": self.step_index,
            "first_line_number": self.first_line_number,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class LastOperation:
    """Sanitized metadata describing the last analyzed valid record."""

    line_number: int
    step_index: int | None
    record_type: str | None
    source: str | None
    status: str | None
    created_at: str | None
    model: str | None
    requested_tools: tuple[str, ...] = ()
    exit_code: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "line_number": self.line_number,
            "step_index": self.step_index,
            "type": self.record_type,
            "source": self.source,
            "status": self.status,
            "created_at": self.created_at,
            "model": self.model,
            "requested_tools": list(self.requested_tools),
            "exit_code": self.exit_code,
        }


@dataclass(frozen=True, slots=True)
class TokenSummary:
    """Raw and carefully scoped calculated token statistics."""

    model_invocations: int
    invocations_with_any_usage: int
    invocations_with_complete_usage: int
    invocations_with_partial_usage: int
    invocations_without_usage: int
    invocations_with_invalid_usage: int
    invalid_input_fields: int
    invalid_cache_read_fields: int
    invalid_output_fields: int
    input_reporting_invocations: int
    cache_read_reporting_invocations: int
    output_reporting_invocations: int
    known_input_tokens: int | None
    known_cache_read_tokens: int | None
    known_output_tokens: int | None
    measurement_coverage_pct: float | None
    complete_coverage_pct: float | None
    input_coverage_pct: float | None
    cache_read_coverage_pct: float | None
    output_coverage_pct: float | None
    coverage_status: str
    cache_mode: CacheMode
    cache_accounting_basis: str
    cache_semantics_status: str
    compatible_combined_input_invocations: int
    known_combined_input_tokens: int | None
    compatible_processed_invocations: int
    known_processed_tokens: int | None
    cache_hit_ratio_compatible_invocations: int
    cache_hit_ratio_pct: float | None
    inconsistent_cache_records: int
    informational_cache_observations: int
    has_inconsistencies: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_invocations": self.model_invocations,
            "invocations_with_any_usage": self.invocations_with_any_usage,
            "invocations_with_complete_usage": self.invocations_with_complete_usage,
            "invocations_with_partial_usage": self.invocations_with_partial_usage,
            "invocations_without_usage": self.invocations_without_usage,
            "invocations_with_invalid_usage": self.invocations_with_invalid_usage,
            "invalid_input_fields": self.invalid_input_fields,
            "invalid_cache_read_fields": self.invalid_cache_read_fields,
            "invalid_output_fields": self.invalid_output_fields,
            "input_reporting_invocations": self.input_reporting_invocations,
            "cache_read_reporting_invocations": self.cache_read_reporting_invocations,
            "output_reporting_invocations": self.output_reporting_invocations,
            "known_input_tokens": self.known_input_tokens,
            "known_cache_read_tokens": self.known_cache_read_tokens,
            "known_output_tokens": self.known_output_tokens,
            "measurement_coverage_pct": self.measurement_coverage_pct,
            "complete_coverage_pct": self.complete_coverage_pct,
            "input_coverage_pct": self.input_coverage_pct,
            "cache_read_coverage_pct": self.cache_read_coverage_pct,
            "output_coverage_pct": self.output_coverage_pct,
            "coverage_status": self.coverage_status,
            "cache_mode": self.cache_mode,
            "cache_accounting_basis": self.cache_accounting_basis,
            "cache_semantics_status": self.cache_semantics_status,
            "compatible_combined_input_invocations": self.compatible_combined_input_invocations,
            "known_combined_input_tokens": self.known_combined_input_tokens,
            "compatible_processed_invocations": self.compatible_processed_invocations,
            "known_processed_tokens": self.known_processed_tokens,
            "cache_hit_ratio_compatible_invocations": self.cache_hit_ratio_compatible_invocations,
            "cache_hit_ratio_pct": self.cache_hit_ratio_pct,
            "inconsistent_cache_records": self.inconsistent_cache_records,
            "informational_cache_observations": self.informational_cache_observations,
            "has_inconsistencies": self.has_inconsistencies,
        }


@dataclass(frozen=True, slots=True)
class SessionReport:
    """Complete, sanitized analysis report for one transcript."""

    schema_version: str
    package_version: str
    source_format: str
    source_file_name: str
    analysis_status: str
    total_records: int
    valid_records: int
    recognized_records: int
    unrecognized_records: int
    unknown_record_type_count: int
    unknown_record_source_count: int
    invalid_records: int
    empty_lines: int
    malformed_json_count: int
    incomplete_final_record_count: int
    unsupported_root_type_count: int
    decode_error_count: int
    exact_duplicates_skipped: int
    conflicting_duplicates: int
    step_index_collisions: int
    records_without_reliable_id: int
    transcript_truncated_records: int
    transcript_explicitly_untruncated_records: int
    transcript_truncation_unknown_records: int
    transcript_truncation_invalid_metadata_records: int
    transcript_truncated_field_counts: dict[str, int]
    tool_activity_may_be_incomplete: bool
    user_requests: int
    models: dict[str, int]
    rejected_model_name_count: int
    tool_calls_requested: dict[str, int]
    rejected_tool_name_count: int
    file_read_requests: int
    file_modification_requests: int
    command_execution_requests: int
    other_tool_requests: int
    observed_command_results: int
    observed_exit_code_zero: int
    observed_exit_code_nonzero: int
    observed_exit_code_counts: dict[str, int]
    unconfirmed_exit_code_observations: int
    command_results_paired_turn_based: int
    command_results_association_unknown: int
    command_requests_without_observed_result: int
    session_start_utc: str | None
    session_end_utc: str | None
    last_recorded_operation: LastOperation | None
    tokens: TokenSummary
    has_inconsistencies: bool
    diagnostic_count: int
    diagnostics_truncated: bool
    diagnostics: tuple[DiagnosticEntry, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "package_version": self.package_version,
            "source_format": self.source_format,
            "source_file_name": self.source_file_name,
            "analysis_status": self.analysis_status,
            "records": {
                "total": self.total_records,
                "valid": self.valid_records,
                "recognized": self.recognized_records,
                "unrecognized": self.unrecognized_records,
                "unknown_record_types": self.unknown_record_type_count,
                "unknown_record_sources": self.unknown_record_source_count,
                "invalid": self.invalid_records,
                "empty_lines": self.empty_lines,
                "malformed_json": self.malformed_json_count,
                "incomplete_final_record": self.incomplete_final_record_count,
                "unsupported_root_type": self.unsupported_root_type_count,
                "decode_errors": self.decode_error_count,
                "exact_duplicates_skipped": self.exact_duplicates_skipped,
                "conflicting_duplicates": self.conflicting_duplicates,
                "step_index_collisions": self.step_index_collisions,
                "without_reliable_id": self.records_without_reliable_id,
                "transcript_truncation": {
                    "note": (
                        "Tracks structured truncated_fields metadata inside transcript "
                        "records. Distinct from diagnostics_truncated (display cap on "
                        "the diagnostic list)."
                    ),
                    "truncated_records": self.transcript_truncated_records,
                    "explicitly_untruncated_records": (
                        self.transcript_explicitly_untruncated_records
                    ),
                    "unknown_completeness_records": self.transcript_truncation_unknown_records,
                    "invalid_metadata_records": (
                        self.transcript_truncation_invalid_metadata_records
                    ),
                    "truncated_field_counts": dict(self.transcript_truncated_field_counts),
                    "tool_calls_truncated": self.tool_activity_may_be_incomplete,
                    "warning": (
                        "tool_calls appears in truncated_fields; tool activity, command "
                        "counts, and file modification request counts may be incomplete."
                        if self.tool_activity_may_be_incomplete
                        else None
                    ),
                },
            },
            "session": {
                "start_utc": self.session_start_utc,
                "end_utc": self.session_end_utc,
                "user_requests": self.user_requests,
                "models": dict(self.models),
                "rejected_model_name_count": self.rejected_model_name_count,
                "last_recorded_operation": (
                    self.last_recorded_operation.to_dict()
                    if self.last_recorded_operation is not None
                    else None
                ),
            },
            "operations": {
                "note": (
                    "Requested actions are derived from PLANNER_RESPONSE tool_calls and "
                    "are not independently verified outcomes. Exit codes are structured "
                    "observations only (Windows PowerShell 5.1 may collapse non-zero "
                    "native exit codes to 1). Prose mentions of errors are ignored."
                ),
                "tool_calls_requested": dict(self.tool_calls_requested),
                "rejected_tool_name_count": self.rejected_tool_name_count,
                "file_read_requests": self.file_read_requests,
                "file_modification_requests": self.file_modification_requests,
                "command_execution_requests": self.command_execution_requests,
                "other_tool_requests": self.other_tool_requests,
                "observed_command_results": self.observed_command_results,
                "observed_exit_code_zero": self.observed_exit_code_zero,
                "observed_exit_code_nonzero": self.observed_exit_code_nonzero,
                "observed_exit_code_counts": dict(self.observed_exit_code_counts),
                "unconfirmed_exit_code_observations": self.unconfirmed_exit_code_observations,
                "command_results_paired_turn_based": self.command_results_paired_turn_based,
                "command_results_association_note": (
                    "Associations are inferred from turn boundaries only (no tool_call_id "
                    "on GENERIC result records). Multi-command turns are reported as unknown."
                ),
                "tool_activity_may_be_incomplete": self.tool_activity_may_be_incomplete,
                "command_results_association_unknown": self.command_results_association_unknown,
                "command_requests_without_observed_result": (
                    self.command_requests_without_observed_result
                ),
            },
            "tokens": self.tokens.to_dict(),
            "transparency": {
                "has_inconsistencies": self.has_inconsistencies,
                "measurement_completeness": self.tokens.coverage_status,
                "metric_classifications": {
                    "record_counts": "recorded",
                    "session_timestamps": "recorded",
                    "raw_token_totals": (
                        "inconsistent"
                        if self.tokens.has_inconsistencies
                        else self.tokens.coverage_status
                    ),
                    "measurement_coverage": "calculated",
                    "combined_input_and_processed_tokens": self.tokens.cache_semantics_status,
                    "cache_hit_ratio": self.tokens.cache_semantics_status,
                    "requested_operations": "recorded",
                    "observed_exit_codes": "recorded",
                    "command_result_association": (
                        "inferred"
                        if self.command_results_paired_turn_based > 0
                        else "unavailable"
                    ),
                    "file_modification_verification": "unavailable",
                    "costs_savings_quotas_context_window": "unavailable",
                },
                "memory_note": (
                    "Streaming JSONL read with O(u) auxiliary memory for duplicate and "
                    "step-index collision fingerprints, where u is the number of unique "
                    "record identities."
                ),
                "non_fabrication_note": (
                    "Monetary costs, savings, subscription quotas, and context-window "
                    "occupancy are intentionally not computed."
                ),
            },
            "diagnostic_count": self.diagnostic_count,
            "diagnostics_truncated": self.diagnostics_truncated,
            "diagnostic_list_truncated": self.diagnostics_truncated,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }


def analyze_transcript(
    path: Path,
    *,
    cache_mode: CacheMode = "antigravity-exclusive",
    max_bytes: int | None = None,
) -> SessionReport:
    """Stream and analyze one explicitly supplied Antigravity JSONL transcript.

    Args:
        path: Explicit path to a JSONL transcript file.
        cache_mode: Cache accounting convention to apply for combined metrics.
            Defaults to ``"antigravity-exclusive"`` (experimentally inferred).
        max_bytes: Optional fixed byte boundary for deterministic snapshot runs.
    """
    if cache_mode not in CACHE_MODES:
        raise ValueError(f"Unsupported cache_mode: {cache_mode!r}. Expected one of {CACHE_MODES}.")

    input_includes_cache, cache_basis, cache_semantics_status = _cache_mode_metadata(cache_mode)

    total_records = 0
    valid_records = 0
    recognized_records = 0
    unrecognized_records = 0
    unknown_record_type_count = 0
    unknown_record_source_count = 0
    invalid_records = 0
    empty_lines = 0
    malformed_json_count = 0
    incomplete_final_record_count = 0
    unsupported_root_type_count = 0
    decode_error_count = 0

    # O(u) auxiliary state for duplicate and step-index collision detection.
    seen_by_identity: dict[tuple[int, str, str], tuple[str, int]] = {}
    seen_steps: dict[int, tuple[str, str, int]] = {}
    exact_duplicates_skipped = 0
    conflicting_duplicates = 0
    step_index_collisions = 0
    records_without_reliable_id = 0

    transcript_truncated_records = 0
    transcript_explicitly_untruncated_records = 0
    transcript_truncation_unknown_records = 0
    transcript_truncation_invalid_metadata_records = 0
    transcript_truncated_field_counts: Counter[str] = Counter()

    diagnostics: list[DiagnosticEntry] = []
    diagnostic_count = 0

    def add_diag(
        line_number: int,
        kind: str,
        *,
        step_index: int | None = None,
        first_line_number: int | None = None,
        detail: str | None = None,
    ) -> None:
        nonlocal diagnostic_count
        diagnostic_count += 1
        if len(diagnostics) < MAX_DIAGNOSTICS:
            diagnostics.append(
                DiagnosticEntry(
                    line_number=line_number,
                    kind=kind,
                    step_index=step_index,
                    first_line_number=first_line_number,
                    detail=detail,
                )
            )

    user_requests = 0
    models: Counter[str] = Counter()
    rejected_model_name_count = 0

    tool_calls_requested: Counter[str] = Counter()
    rejected_tool_name_count = 0
    file_read_requests = 0
    file_modification_requests = 0
    command_execution_requests = 0
    other_tool_requests = 0

    observed_command_results = 0
    observed_exit_code_zero = 0
    observed_exit_code_nonzero = 0
    observed_exit_code_counts: Counter[str] = Counter()
    unconfirmed_exit_code_observations = 0

    # Conservative per-turn command-to-result pairing (no tool_call_id in transcript).
    turn_cmd_requests = 0
    turn_cmd_results = 0
    command_results_paired_turn_based = 0
    command_results_association_unknown = 0
    command_requests_without_observed_result = 0

    def flush_turn_commands() -> None:
        nonlocal turn_cmd_requests, turn_cmd_results
        nonlocal command_results_paired_turn_based
        nonlocal command_results_association_unknown
        nonlocal command_requests_without_observed_result
        if turn_cmd_requests == 1 and turn_cmd_results == 1:
            command_results_paired_turn_based += 1
        else:
            if turn_cmd_results > 0:
                command_results_association_unknown += turn_cmd_results
            if turn_cmd_requests > turn_cmd_results:
                command_requests_without_observed_result += turn_cmd_requests - turn_cmd_results
        turn_cmd_requests = 0
        turn_cmd_results = 0

    session_start_utc: str | None = None
    session_end_utc: str | None = None
    last_op: LastOperation | None = None

    # Token accumulators (never coerce missing None into 0).
    model_invocations = 0
    invocations_with_any_usage = 0
    invocations_with_complete_usage = 0
    invocations_with_partial_usage = 0
    invocations_without_usage = 0
    invocations_with_invalid_usage = 0
    invalid_input_fields = 0
    invalid_cache_read_fields = 0
    invalid_output_fields = 0

    input_reporting = 0
    cache_read_reporting = 0
    output_reporting = 0
    known_input_sum = 0
    known_cache_read_sum = 0
    known_output_sum = 0

    compatible_combined_input_invocations = 0
    compatible_combined_input_sum = 0
    compatible_processed_invocations = 0
    compatible_processed_sum = 0
    cache_hit_compatible_invocations = 0
    cache_hit_cache_sum = 0
    cache_hit_prompt_sum = 0

    inconsistent_cache_records = 0
    informational_cache_observations = 0
    prev_effective_prompt: int | None = None
    has_token_inconsistency = False
    has_any_inconsistency = False

    for event in iter_transcript_records(path, max_bytes=max_bytes):
        if event.kind == "empty":
            empty_lines += 1
            continue

        total_records += 1

        if event.kind != "record":
            invalid_records += 1
            has_any_inconsistency = True
            if event.kind == "malformed_json":
                malformed_json_count += 1
                err_detail = (
                    f"Invalid JSON line ({event.error_type})."
                    if event.error_type
                    else "Invalid JSON line."
                )
                add_diag(event.line_number, "malformed_json", detail=err_detail)
            elif event.kind == "incomplete_final_record":
                incomplete_final_record_count += 1
                add_diag(
                    event.line_number,
                    "incomplete_final_record",
                    detail="Final line ended without newline and failed JSON parsing.",
                )
            elif event.kind == "unsupported_root_type":
                unsupported_root_type_count += 1
                add_diag(
                    event.line_number,
                    "unsupported_root_type",
                    detail=f"Expected JSON object, got {event.root_type}.",
                )
            elif event.kind == "decode_error":
                decode_error_count += 1
                add_diag(
                    event.line_number,
                    "decode_error",
                    detail="Line could not be decoded as UTF-8.",
                )
            continue

        record = event.record
        assert record is not None
        valid_records += 1

        raw_step = record.get("step_index")
        step_index = raw_step if (_is_real_int(raw_step) and raw_step >= 0) else None
        raw_type = record.get("type")
        raw_source = record.get("source")
        has_known_type = isinstance(raw_type, str) and raw_type in KNOWN_RECORD_TYPES
        has_known_source = isinstance(raw_source, str) and raw_source in KNOWN_SOURCES
        if has_known_type and has_known_source:
            recognized_records += 1
        else:
            unrecognized_records += 1
            if not has_known_type:
                unknown_record_type_count += 1
                add_diag(
                    event.line_number,
                    "unknown_record_type",
                    step_index=step_index,
                    detail="Record type is missing or not a recognized Antigravity type.",
                )
            if not has_known_source:
                unknown_record_source_count += 1
                add_diag(
                    event.line_number,
                    "unknown_record_source",
                    step_index=step_index,
                    detail="Record source is missing or not a recognized Antigravity source.",
                )
        rec_type = _validate_enum(raw_type, KNOWN_RECORD_TYPES)
        rec_source = _validate_enum(raw_source, KNOWN_SOURCES)
        rec_status = _validate_enum(record.get("status"), KNOWN_STATUSES)
        created_at = _validate_timestamp(record.get("created_at"))

        has_reliable_id = (
            step_index is not None
            and isinstance(raw_type, str)
            and bool(raw_type)
            and isinstance(raw_source, str)
            and bool(raw_source)
        )

        if has_reliable_id:
            assert step_index is not None and isinstance(raw_type, str) and isinstance(raw_source, str)
            id_key = (step_index, raw_type, raw_source)
            fingerprint = _canonical_fingerprint(record)
            if fingerprint is None:
                records_without_reliable_id += 1
                has_any_inconsistency = True
                add_diag(
                    event.line_number,
                    "fingerprint_error",
                    step_index=step_index,
                    detail="Record could not be fingerprinted safely (e.g., nesting limit).",
                )
            else:
                prev_id = seen_by_identity.get(id_key)
                if prev_id is not None:
                    prev_fp, first_line = prev_id
                    if prev_fp == fingerprint:
                        exact_duplicates_skipped += 1
                        continue
                    # Conflicting duplicate: deterministic first-record-wins policy.
                    conflicting_duplicates += 1
                    has_any_inconsistency = True
                    if raw_type == "PLANNER_RESPONSE":
                        has_token_inconsistency = True
                    add_diag(
                        event.line_number,
                        "conflicting_duplicate",
                        step_index=step_index,
                        first_line_number=first_line,
                        detail="Same reliable identity with different content; kept first record.",
                    )
                    continue

                # Detect unexpected step_index collisions across different types/sources.
                prev_step = seen_steps.get(step_index)
                if prev_step is not None:
                    p_type, p_source, p_line = prev_step
                    if (p_type, p_source) != (raw_type, raw_source):
                        step_index_collisions += 1
                        has_any_inconsistency = True
                        add_diag(
                            event.line_number,
                            "step_index_collision",
                            step_index=step_index,
                            first_line_number=p_line,
                            detail="Shared step_index across different record type or source.",
                        )
                else:
                    seen_steps[step_index] = (raw_type, raw_source, event.line_number)

                seen_by_identity[id_key] = (fingerprint, event.line_number)
        else:
            records_without_reliable_id += 1

        if created_at is not None:
            if session_start_utc is None or created_at < session_start_utc:
                session_start_utc = created_at
            if session_end_utc is None or created_at > session_end_utc:
                session_end_utc = created_at

        # Structured transcript content truncation metadata (distinct from diagnostic list cap).
        if "truncated_fields" not in record or record.get("truncated_fields") is None:
            transcript_truncation_unknown_records += 1
        else:
            raw_tf = record.get("truncated_fields")
            if isinstance(raw_tf, list):
                if len(raw_tf) == 0:
                    transcript_explicitly_untruncated_records += 1
                else:
                    transcript_truncated_records += 1
                    safe_fields: list[str] = []
                    for item in raw_tf:
                        if isinstance(item, str) and item in KNOWN_TRUNCATED_FIELDS:
                            transcript_truncated_field_counts[item] += 1
                            if item not in safe_fields:
                                safe_fields.append(item)
                        else:
                            transcript_truncated_field_counts["<other>"] += 1
                    fields_label = ", ".join(safe_fields) if safe_fields else "<other>"
                    add_diag(
                        event.line_number,
                        "transcript_content_truncated",
                        step_index=step_index,
                        detail=f"Record reports truncated_fields: {fields_label}.",
                    )
            else:
                transcript_truncation_unknown_records += 1
                transcript_truncation_invalid_metadata_records += 1
                has_any_inconsistency = True
                add_diag(
                    event.line_number,
                    "invalid_truncated_fields",
                    step_index=step_index,
                    detail="truncated_fields was not a list.",
                )

        safe_model: str | None = None
        requested_tools_list: list[str] = []
        valid_exit_code: int | None = None

        if rec_type == "USER_INPUT":
            user_requests += 1

        elif rec_type == "PLANNER_RESPONSE":
            flush_turn_commands()
            model_invocations += 1

            raw_model = record.get("model")
            if raw_model is not None:
                safe_model = _validate_identifier(raw_model, MODEL_NAME_PATTERN)
                if safe_model is not None:
                    models[safe_model] += 1
                else:
                    rejected_model_name_count += 1

            # Tool call requests (never treated as verified execution outcomes).
            tool_calls = record.get("tool_calls")
            if isinstance(tool_calls, list):
                for tc in tool_calls:
                    if not isinstance(tc, dict):
                        continue
                    tc_name = _validate_identifier(tc.get("name"), TOOL_NAME_PATTERN)
                    if tc_name is None:
                        rejected_tool_name_count += 1
                        other_tool_requests += 1
                        requested_tools_list.append("<rejected>")
                        continue
                    tool_calls_requested[tc_name] += 1
                    requested_tools_list.append(tc_name)
                    if tc_name in FILE_READ_TOOLS:
                        file_read_requests += 1
                    elif tc_name in FILE_MODIFY_TOOLS:
                        file_modification_requests += 1
                    elif tc_name in COMMAND_TOOLS:
                        command_execution_requests += 1
                        turn_cmd_requests += 1
                    else:
                        other_tool_requests += 1

            # Token usage accounting: validate each field independently via TokenUsage.
            valid_in, bad_in = _validate_single_token_field(
                "input_tokens", record.get("input_tokens")
            )
            valid_cache, bad_cache = _validate_single_token_field(
                "cache_read_tokens", record.get("cache_read_tokens")
            )
            valid_out, bad_out = _validate_single_token_field(
                "output_tokens", record.get("output_tokens")
            )

            any_invalid = bad_in or bad_cache or bad_out
            if any_invalid:
                invocations_with_invalid_usage += 1
                has_token_inconsistency = True
                has_any_inconsistency = True
                if bad_in:
                    invalid_input_fields += 1
                    add_diag(
                        event.line_number,
                        "invalid_token_field",
                        step_index=step_index,
                        detail="Invalid input_tokens value; excluded without coercing to 0.",
                    )
                if bad_cache:
                    invalid_cache_read_fields += 1
                    add_diag(
                        event.line_number,
                        "invalid_token_field",
                        step_index=step_index,
                        detail=(
                            "Invalid cache_read_tokens value; excluded without coercing to 0."
                        ),
                    )
                if bad_out:
                    invalid_output_fields += 1
                    add_diag(
                        event.line_number,
                        "invalid_token_field",
                        step_index=step_index,
                        detail="Invalid output_tokens value; excluded without coercing to 0.",
                    )

            usage = TokenUsage(
                input_tokens=valid_in,
                cache_read_tokens=valid_cache,
                output_tokens=valid_out,
                provider="antigravity" if cache_mode == "antigravity-exclusive" else None,
                input_includes_cache=input_includes_cache,
            )

            present_fields = sum(
                v is not None
                for v in (usage.input_tokens, usage.cache_read_tokens, usage.output_tokens)
            )
            if present_fields == 0:
                if not any_invalid:
                    invocations_without_usage += 1
            else:
                invocations_with_any_usage += 1
                if present_fields == 3:
                    invocations_with_complete_usage += 1
                else:
                    invocations_with_partial_usage += 1

            if usage.input_tokens is not None:
                input_reporting += 1
                known_input_sum += usage.input_tokens
            if usage.cache_read_tokens is not None:
                cache_read_reporting += 1
                known_cache_read_sum += usage.cache_read_tokens
            if usage.output_tokens is not None:
                output_reporting += 1
                known_output_sum += usage.output_tokens

            # Cache consistency checks (raw totals are always preserved).
            record_cache_inconsistent = False
            if (
                cache_mode == "inclusive"
                and usage.input_tokens is not None
                and usage.cache_read_tokens is not None
                and usage.cache_read_tokens > usage.input_tokens
            ):
                # Genuine mathematical inconsistency in inclusive mode.
                record_cache_inconsistent = True
                inconsistent_cache_records += 1
                has_token_inconsistency = True
                has_any_inconsistency = True
                add_diag(
                    event.line_number,
                    "cache_exceeds_inclusive_input",
                    step_index=step_index,
                    detail="cache_read_tokens exceeded input_tokens in inclusive mode.",
                )
            elif (
                cache_mode == "antigravity-exclusive"
                and prev_effective_prompt is not None
                and usage.cache_read_tokens is not None
                and usage.cache_read_tokens > prev_effective_prompt
            ):
                # Informational observation only: previous prompt total is not a strict
                # mathematical upper bound. Record remains eligible for aggregate metrics.
                informational_cache_observations += 1
                add_diag(
                    event.line_number,
                    "cache_exceeds_previous_prompt",
                    step_index=step_index,
                    detail=(
                        "Informational: cache_read_tokens exceeded previous effective "
                        "prompt total; record retained in aggregate cache-hit calculation."
                    ),
                )

            eff_prompt = usage.effective_prompt_tokens
            if eff_prompt is not None:
                compatible_combined_input_invocations += 1
                compatible_combined_input_sum += eff_prompt
                if usage.output_tokens is not None:
                    compatible_processed_invocations += 1
                    compatible_processed_sum += eff_prompt + usage.output_tokens
                if usage.cache_read_tokens is not None and not record_cache_inconsistent:
                    cache_hit_compatible_invocations += 1
                    cache_hit_cache_sum += usage.cache_read_tokens
                    cache_hit_prompt_sum += eff_prompt
                prev_effective_prompt = eff_prompt

        # Structured execution evidence restricted to supported execution record types.
        if "exit_code" in record:
            raw_exit = record.get("exit_code")
            is_supported_exec = (
                raw_type in SUPPORTED_EXECUTION_RESULT_TYPES
                and raw_source in SUPPORTED_EXECUTION_RESULT_SOURCES
            )
            if is_supported_exec:
                if _is_real_int(raw_exit):
                    valid_exit_code = raw_exit
                    observed_command_results += 1
                    turn_cmd_results += 1
                    observed_exit_code_counts[str(raw_exit)] += 1
                    if raw_exit == 0:
                        observed_exit_code_zero += 1
                    else:
                        observed_exit_code_nonzero += 1
                else:
                    has_any_inconsistency = True
                    add_diag(
                        event.line_number,
                        "invalid_exit_code",
                        step_index=step_index,
                        detail="exit_code was not an integer.",
                    )
            else:
                if _is_real_int(raw_exit):
                    unconfirmed_exit_code_observations += 1
                else:
                    add_diag(
                        event.line_number,
                        "invalid_exit_code",
                        step_index=step_index,
                        detail="exit_code on unsupported record type was not an integer.",
                    )
                has_any_inconsistency = True
                add_diag(
                    event.line_number,
                    "unconfirmed_exit_code_record",
                    step_index=step_index,
                    detail=(
                        "exit_code appeared on an unsupported record type/source; "
                        "not counted as an observed command result."
                    ),
                )

        last_op = LastOperation(
            line_number=event.line_number,
            step_index=step_index,
            record_type=rec_type,
            source=rec_source,
            status=rec_status,
            created_at=created_at,
            model=safe_model,
            requested_tools=tuple(requested_tools_list),
            exit_code=valid_exit_code,
        )

    flush_turn_commands()

    if model_invocations == 0:
        coverage_status = "unavailable"
    elif (
        invocations_with_complete_usage == model_invocations
        and invocations_with_invalid_usage == 0
    ):
        coverage_status = "complete"
    elif invocations_with_any_usage == 0:
        coverage_status = "unavailable"
    else:
        coverage_status = "partial"

    known_input_tokens = known_input_sum if input_reporting > 0 else None
    known_cache_read_tokens = known_cache_read_sum if cache_read_reporting > 0 else None
    known_output_tokens = known_output_sum if output_reporting > 0 else None

    known_combined_input_tokens = (
        compatible_combined_input_sum if compatible_combined_input_invocations > 0 else None
    )
    known_processed_tokens = (
        compatible_processed_sum if compatible_processed_invocations > 0 else None
    )
    cache_hit_ratio_pct = (
        round((cache_hit_cache_sum * 100.0) / cache_hit_prompt_sum, 2)
        if cache_hit_compatible_invocations > 0 and cache_hit_prompt_sum > 0
        else None
    )

    tokens = TokenSummary(
        model_invocations=model_invocations,
        invocations_with_any_usage=invocations_with_any_usage,
        invocations_with_complete_usage=invocations_with_complete_usage,
        invocations_with_partial_usage=invocations_with_partial_usage,
        invocations_without_usage=invocations_without_usage,
        invocations_with_invalid_usage=invocations_with_invalid_usage,
        invalid_input_fields=invalid_input_fields,
        invalid_cache_read_fields=invalid_cache_read_fields,
        invalid_output_fields=invalid_output_fields,
        input_reporting_invocations=input_reporting,
        cache_read_reporting_invocations=cache_read_reporting,
        output_reporting_invocations=output_reporting,
        known_input_tokens=known_input_tokens,
        known_cache_read_tokens=known_cache_read_tokens,
        known_output_tokens=known_output_tokens,
        measurement_coverage_pct=_pct(invocations_with_any_usage, model_invocations),
        complete_coverage_pct=_pct(invocations_with_complete_usage, model_invocations),
        input_coverage_pct=_pct(input_reporting, model_invocations),
        cache_read_coverage_pct=_pct(cache_read_reporting, model_invocations),
        output_coverage_pct=_pct(output_reporting, model_invocations),
        coverage_status=coverage_status,
        cache_mode=cache_mode,
        cache_accounting_basis=cache_basis,
        cache_semantics_status=cache_semantics_status,
        compatible_combined_input_invocations=compatible_combined_input_invocations,
        known_combined_input_tokens=known_combined_input_tokens,
        compatible_processed_invocations=compatible_processed_invocations,
        known_processed_tokens=known_processed_tokens,
        cache_hit_ratio_compatible_invocations=cache_hit_compatible_invocations,
        cache_hit_ratio_pct=cache_hit_ratio_pct,
        inconsistent_cache_records=inconsistent_cache_records,
        informational_cache_observations=informational_cache_observations,
        has_inconsistencies=has_token_inconsistency,
    )

    if total_records == 0:
        analysis_status = "empty"
    elif valid_records == 0:
        analysis_status = "malformed"
    elif recognized_records == 0:
        analysis_status = "unsupported_format"
    elif unrecognized_records > 0 or invalid_records > 0:
        analysis_status = "partial_analysis"
    else:
        analysis_status = "ok"

    tool_activity_may_be_incomplete = transcript_truncated_field_counts.get("tool_calls", 0) > 0

    return SessionReport(
        schema_version=SCHEMA_VERSION,
        package_version=PACKAGE_VERSION,
        source_format=SOURCE_FORMAT,
        source_file_name=_sanitize_file_name(path),
        analysis_status=analysis_status,
        total_records=total_records,
        valid_records=valid_records,
        recognized_records=recognized_records,
        unrecognized_records=unrecognized_records,
        unknown_record_type_count=unknown_record_type_count,
        unknown_record_source_count=unknown_record_source_count,
        invalid_records=invalid_records,
        empty_lines=empty_lines,
        malformed_json_count=malformed_json_count,
        incomplete_final_record_count=incomplete_final_record_count,
        unsupported_root_type_count=unsupported_root_type_count,
        decode_error_count=decode_error_count,
        exact_duplicates_skipped=exact_duplicates_skipped,
        conflicting_duplicates=conflicting_duplicates,
        step_index_collisions=step_index_collisions,
        records_without_reliable_id=records_without_reliable_id,
        transcript_truncated_records=transcript_truncated_records,
        transcript_explicitly_untruncated_records=transcript_explicitly_untruncated_records,
        transcript_truncation_unknown_records=transcript_truncation_unknown_records,
        transcript_truncation_invalid_metadata_records=(
            transcript_truncation_invalid_metadata_records
        ),
        transcript_truncated_field_counts=dict(transcript_truncated_field_counts.most_common()),
        tool_activity_may_be_incomplete=tool_activity_may_be_incomplete,
        user_requests=user_requests,
        models=dict(models.most_common()),
        rejected_model_name_count=rejected_model_name_count,
        tool_calls_requested=dict(tool_calls_requested.most_common()),
        rejected_tool_name_count=rejected_tool_name_count,
        file_read_requests=file_read_requests,
        file_modification_requests=file_modification_requests,
        command_execution_requests=command_execution_requests,
        other_tool_requests=other_tool_requests,
        observed_command_results=observed_command_results,
        observed_exit_code_zero=observed_exit_code_zero,
        observed_exit_code_nonzero=observed_exit_code_nonzero,
        observed_exit_code_counts=dict(observed_exit_code_counts),
        unconfirmed_exit_code_observations=unconfirmed_exit_code_observations,
        command_results_paired_turn_based=command_results_paired_turn_based,
        command_results_association_unknown=command_results_association_unknown,
        command_requests_without_observed_result=command_requests_without_observed_result,
        session_start_utc=session_start_utc,
        session_end_utc=session_end_utc,
        last_recorded_operation=last_op,
        tokens=tokens,
        has_inconsistencies=has_any_inconsistency,
        diagnostic_count=diagnostic_count,
        diagnostics_truncated=diagnostic_count > len(diagnostics),
        diagnostics=tuple(diagnostics),
    )
