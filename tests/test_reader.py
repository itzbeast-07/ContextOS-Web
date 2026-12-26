"""Automated unittest suite for contextos.reader."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from contextos.reader import TranscriptReadError, iter_transcript_records  # noqa: E402


class TestTranscriptReader(unittest.TestCase):
    def test_streams_valid_utf8_and_skips_empty_lines_with_line_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            content = (
                json.dumps({"step_index": 0, "text": "héllo 🌍"}) + "\n"
                "\n"
                "   \n"
                + json.dumps({"step_index": 1, "text": "world"}) + "\n"
            )
            p.write_bytes(content.encode("utf-8"))

            events = list(iter_transcript_records(p))
            self.assertEqual([e.kind for e in events], ["record", "empty", "empty", "record"])
            self.assertEqual([e.line_number for e in events], [1, 2, 3, 4])
            self.assertEqual(events[0].record["text"], "héllo 🌍")

    def test_empty_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            p.write_bytes(b"")
            self.assertEqual(list(iter_transcript_records(p)), [])

    def test_missing_file_raises_sanitized_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "secret_user_dir" / "notes.jsonl"
            with self.assertRaises(TranscriptReadError) as ctx:
                list(iter_transcript_records(missing))
            msg = str(ctx.exception)
            self.assertNotIn("secret_user_dir", msg)
            self.assertNotIn("notes.jsonl", msg)

    def test_directory_raises_sanitized_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(TranscriptReadError) as ctx:
                list(iter_transcript_records(Path(tmp)))
            self.assertNotIn(tmp, str(ctx.exception))

    def test_malformed_json_and_incomplete_final_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            raw = (
                b'{"step_index": 0}\n'
                b'{not-json SECRET_MID_LINE\n'
                b'{"step_index": 2, "truncated": "SECRET_EOF'
            )
            p.write_bytes(raw)

            events = list(iter_transcript_records(p))
            self.assertEqual(
                [e.kind for e in events],
                ["record", "malformed_json", "incomplete_final_record"],
            )
            self.assertEqual([e.line_number for e in events], [1, 2, 3])
            self.assertNotIn("SECRET", repr(events))

    def test_unsupported_root_types_and_decode_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            raw = b'[1, 2, 3]\n42\n"just a string"\n\xff\xfeinvalid\n{"ok": true}\n'
            p.write_bytes(raw)

            events = list(iter_transcript_records(p))
            self.assertEqual(
                [e.kind for e in events],
                [
                    "unsupported_root_type",
                    "unsupported_root_type",
                    "unsupported_root_type",
                    "decode_error",
                    "record",
                ],
            )
            self.assertEqual(events[0].root_type, "list")
            self.assertEqual(events[1].root_type, "int")
            self.assertEqual(events[2].root_type, "str")
            self.assertEqual(events[3].error_type, "UnicodeDecodeError")

    def test_max_bytes_fixed_snapshot_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            line1 = b'{"step_index": 0}\n'
            line2 = b'{"step_index": 1}\n'
            p.write_bytes(line1 + line2)

            events = list(iter_transcript_records(p, max_bytes=len(line1)))
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].record["step_index"], 0)

            partial = list(iter_transcript_records(p, max_bytes=len(line1) + 5))
            self.assertEqual([e.kind for e in partial], ["record", "incomplete_final_record"])

    def test_leading_utf8_bom_stripped_only_on_first_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            bom = b"\xef\xbb\xbf"
            line1 = bom + b'{"step_index": 0, "type": "USER_INPUT"}\n'
            line2 = bom + b'{"step_index": 1, "type": "USER_INPUT"}\n'
            p.write_bytes(line1 + line2)

            events = list(iter_transcript_records(p))
            # Line 1 BOM stripped cleanly; line 2 BOM is NOT stripped so JSON fails cleanly.
            self.assertEqual([e.kind for e in events], ["record", "malformed_json"])
            self.assertEqual(events[0].record["step_index"], 0)

            # Fixed byte boundary accounts for the 3 BOM bytes on line 1.
            bounded = list(iter_transcript_records(p, max_bytes=len(line1)))
            self.assertEqual(len(bounded), 1)
            self.assertEqual(bounded[0].kind, "record")
            self.assertEqual(bounded[0].record["step_index"], 0)

    def test_oversized_integer_and_deeply_nested_json_continue_safely(self) -> None:
        # Deterministic exception simulation avoids assuming a platform-specific
        # CPython JSON recursion depth or integer string-conversion threshold.
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            line1 = b'{"step_index": 0, "placeholder": "value_error_case"}\n'
            line2 = b'{"step_index": 1, "placeholder": "recursion_error_case"}\n'
            line3 = b'{"step_index": 2, "source": "MODEL", "type": "GENERIC", "exit_code": 0}\n'
            p.write_bytes(line1 + line2 + line3)

            real_loads = json.loads
            calls = 0

            def flaky_loads(text: str) -> object:
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise ValueError("SECRET_INTERNAL_INT_LIMIT")
                if calls == 2:
                    raise RecursionError("SECRET_INTERNAL_DEPTH_LIMIT")
                return real_loads(text)

            with patch("contextos.reader.json.loads", side_effect=flaky_loads):
                events = list(iter_transcript_records(p))

            self.assertEqual(
                [e.kind for e in events],
                ["malformed_json", "malformed_json", "record"],
            )
            self.assertEqual(events[0].error_type, "ValueError")
            self.assertEqual(events[1].error_type, "RecursionError")
            self.assertEqual(events[2].record["step_index"], 2)
            self.assertNotIn("SECRET_INTERNAL", repr(events))

    def test_real_malformed_input_continues_to_next_valid_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "transcript.jsonl"
            p.write_bytes(
                b'{"step_index": 0, broken\n'
                b'{"step_index": 1, "source": "MODEL", "type": "GENERIC", "exit_code": 0}\n'
            )
            events = list(iter_transcript_records(p))
            self.assertEqual([e.kind for e in events], ["malformed_json", "record"])
            self.assertEqual(events[0].error_type, "JSONDecodeError")
            self.assertEqual(events[1].record["step_index"], 1)


if __name__ == "__main__":
    unittest.main()
