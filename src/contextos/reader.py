"""Streaming, read-only UTF-8 JSONL transcript reader.

Reads one explicitly provided file line by line using a generator so the
caller never has to load the entire transcript into memory. Error messages
are sanitized to avoid exposing raw transcript lines, secrets, or absolute
machine paths.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

EventKind = Literal[
    "record",
    "empty",
    "malformed_json",
    "incomplete_final_record",
    "unsupported_root_type",
    "decode_error",
]


class TranscriptReadError(OSError):
    """Raised when the requested transcript cannot be opened or read safely."""


@dataclass(frozen=True, slots=True)
class TranscriptEvent:
    """Single line-level event yielded by ``iter_transcript_records``."""

    line_number: int
    kind: EventKind
    record: dict[str, Any] | None = None
    root_type: str | None = None
    error_type: str | None = None


def _safe_file_label(path: Path) -> str:
    """Return only a generic label or known basename to avoid leaking local paths."""
    if path.name in ("transcript.jsonl", "transcript_full.jsonl"):
        return path.name
    return "transcript file"


def iter_transcript_records(
    path: Path,
    *,
    max_bytes: int | None = None,
) -> Iterator[TranscriptEvent]:
    """Stream one UTF-8 JSONL transcript file line by line.

    Args:
        path: Explicit path to a single JSONL transcript file.
        max_bytes: Optional fixed byte boundary (for deterministic snapshot
            validation). When provided, reading stops at ``max_bytes``.

    Yields:
        ``TranscriptEvent`` instances carrying 1-based line numbers and
        sanitized diagnostics for empty, malformed, incomplete, or
        unsupported lines.

    Raises:
        TranscriptReadError: If the file does not exist, is a directory, or
            cannot be opened/read.
    """
    if max_bytes is not None and (isinstance(max_bytes, bool) or max_bytes < 0):
        raise ValueError("max_bytes must be a non-negative int or None.")

    label = _safe_file_label(path)
    try:
        handle = path.open("rb")
    except FileNotFoundError as exc:
        raise TranscriptReadError(f"Could not find {label}.") from exc
    except IsADirectoryError as exc:
        raise TranscriptReadError(f"Expected a file, got a directory for {label}.") from exc
    except PermissionError as exc:
        raise TranscriptReadError(f"Permission denied while opening {label}.") from exc
    except OSError as exc:
        raise TranscriptReadError(f"Unable to open {label} ({type(exc).__name__}).") from exc

    bytes_read = 0
    line_number = 0
    with handle:
        while True:
            if max_bytes is not None:
                remaining = max_bytes - bytes_read
                if remaining <= 0:
                    break
                try:
                    raw_line = handle.readline(remaining)
                except OSError as exc:
                    raise TranscriptReadError(
                        f"Unable to read {label} ({type(exc).__name__})."
                    ) from exc
            else:
                try:
                    raw_line = handle.readline()
                except OSError as exc:
                    raise TranscriptReadError(
                        f"Unable to read {label} ({type(exc).__name__})."
                    ) from exc

            if not raw_line:
                break

            bytes_read += len(raw_line)
            line_number += 1
            ended_with_newline = raw_line.endswith(b"\n")
            decode_bytes = (
                raw_line[3:]
                if line_number == 1 and raw_line.startswith(b"\xef\xbb\xbf")
                else raw_line
            )

            try:
                text = decode_bytes.decode("utf-8")
            except UnicodeDecodeError:
                yield TranscriptEvent(
                    line_number=line_number,
                    kind="decode_error",
                    error_type="UnicodeDecodeError",
                )
                continue

            stripped = text.strip()
            if not stripped:
                yield TranscriptEvent(line_number=line_number, kind="empty")
                continue

            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                # An unparseable line without a trailing newline at EOF (or at the
                # fixed byte boundary) is classified as an incomplete final record.
                is_at_boundary = False
                if not ended_with_newline:
                    if max_bytes is not None and bytes_read >= max_bytes:
                        is_at_boundary = True
                    else:
                        peek_pos = handle.tell()
                        is_at_boundary = handle.read(1) == b""
                        handle.seek(peek_pos)
                if is_at_boundary:
                    yield TranscriptEvent(
                        line_number=line_number,
                        kind="incomplete_final_record",
                        error_type="JSONDecodeError",
                    )
                else:
                    yield TranscriptEvent(
                        line_number=line_number,
                        kind="malformed_json",
                        error_type="JSONDecodeError",
                    )
                continue
            except (ValueError, RecursionError) as exc:
                # Covers oversized integer string limits (ValueError) and deeply
                # nested JSON payloads (RecursionError) without leaking raw content.
                yield TranscriptEvent(
                    line_number=line_number,
                    kind="malformed_json",
                    error_type=type(exc).__name__,
                )
                continue

            if not isinstance(parsed, dict):
                yield TranscriptEvent(
                    line_number=line_number,
                    kind="unsupported_root_type",
                    root_type=type(parsed).__name__,
                )
                continue

            yield TranscriptEvent(
                line_number=line_number,
                kind="record",
                record=parsed,
            )
