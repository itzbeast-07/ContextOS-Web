"""Automated unittest suite for contextos.token_usage.TokenUsage."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from contextos.token_usage import TokenUsage  # noqa: E402

FIXTURE_TRANSCRIPT = ROOT / "tests" / "fixtures" / "synthetic_transcript.jsonl"


class TestTokenUsage(unittest.TestCase):
    def test_preserves_raw_counts(self) -> None:
        usage = TokenUsage(
            input_tokens=5751,
            cache_read_tokens=23340,
            output_tokens=449,
            provider="antigravity",
            input_includes_cache=False,
        )
        self.assertEqual(usage.input_tokens, 5751)
        self.assertEqual(usage.cache_read_tokens, 23340)
        self.assertEqual(usage.output_tokens, 449)
        self.assertEqual(usage.provider, "antigravity")
        self.assertFalse(usage.input_includes_cache)
        self.assertTrue(usage.has_any_counts)
        self.assertEqual(usage.effective_prompt_tokens, 29091)

    def test_missing_counts_remain_none(self) -> None:
        usage = TokenUsage()
        self.assertIsNone(usage.input_tokens)
        self.assertIsNone(usage.cache_read_tokens)
        self.assertIsNone(usage.output_tokens)
        self.assertFalse(usage.has_any_counts)
        self.assertIsNone(usage.effective_prompt_tokens)

    def test_zero_counts_distinct_from_missing(self) -> None:
        usage = TokenUsage(
            input_tokens=0,
            cache_read_tokens=0,
            output_tokens=0,
            input_includes_cache=False,
        )
        self.assertEqual(usage.input_tokens, 0)
        self.assertEqual(usage.cache_read_tokens, 0)
        self.assertEqual(usage.output_tokens, 0)
        self.assertIsNotNone(usage.input_tokens)
        self.assertIsNotNone(usage.cache_read_tokens)
        self.assertIsNotNone(usage.output_tokens)
        self.assertTrue(usage.has_any_counts)
        self.assertEqual(usage.effective_prompt_tokens, 0)

    def test_does_not_assume_cache_semantics_across_providers(self) -> None:
        unknown = TokenUsage(input_tokens=100, cache_read_tokens=500, output_tokens=20)
        self.assertIsNone(unknown.input_includes_cache)
        self.assertIsNone(unknown.effective_prompt_tokens)

        inclusive = TokenUsage(
            input_tokens=600,
            cache_read_tokens=500,
            output_tokens=20,
            provider="gemini-api",
            input_includes_cache=True,
        )
        self.assertEqual(inclusive.effective_prompt_tokens, 600)

        exclusive_missing_cache = TokenUsage(
            input_tokens=100,
            cache_read_tokens=None,
            output_tokens=20,
            provider="antigravity",
            input_includes_cache=False,
        )
        self.assertIsNone(exclusive_missing_cache.effective_prompt_tokens)

    def test_rejects_negative_counts(self) -> None:
        for field in ("input_tokens", "cache_read_tokens", "output_tokens"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    TokenUsage(**{field: -1})

    def test_rejects_non_integer_and_bool_counts(self) -> None:
        bad_values = [True, False, 1.5, "100", [], {}]
        for field in ("input_tokens", "cache_read_tokens", "output_tokens"):
            for bad in bad_values:
                with self.subTest(field=field, bad=bad):
                    with self.assertRaises(TypeError):
                        TokenUsage(**{field: bad})

    def test_rejects_invalid_metadata_types(self) -> None:
        with self.assertRaises(TypeError):
            TokenUsage(provider=123)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            TokenUsage(input_includes_cache="false")  # type: ignore[arg-type]

    def test_from_mapping_and_to_dict_with_fixture(self) -> None:
        records = [
            json.loads(line)
            for line in FIXTURE_TRANSCRIPT.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        planner_records = [r for r in records if r.get("type") == "PLANNER_RESPONSE"]
        self.assertEqual(len(planner_records), 3)

        u0 = TokenUsage.from_mapping(
            planner_records[0], provider="synthetic", input_includes_cache=False
        )
        self.assertEqual(u0.input_tokens, 1000)
        self.assertEqual(u0.cache_read_tokens, 0)
        self.assertEqual(u0.output_tokens, 120)
        self.assertEqual(u0.effective_prompt_tokens, 1000)

        u1 = TokenUsage.from_mapping(
            planner_records[1], provider="synthetic", input_includes_cache=False
        )
        self.assertEqual(u1.effective_prompt_tokens, 1250)

        u2 = TokenUsage.from_mapping(planner_records[2], provider="synthetic")
        self.assertFalse(u2.has_any_counts)
        self.assertEqual(
            u2.to_dict(),
            {
                "input_tokens": None,
                "cache_read_tokens": None,
                "output_tokens": None,
                "provider": "synthetic",
                "input_includes_cache": None,
            },
        )


if __name__ == "__main__":
    unittest.main()
