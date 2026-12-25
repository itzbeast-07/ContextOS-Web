"""Provider-neutral token usage data model for transcript analysis.

Stores raw provider-reported token counts without assuming that one tool's
accounting convention applies universally across providers. Does not compute
monetary costs or quota consumption.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


def _validate_optional_token_count(field_name: str, value: Any) -> int | None:
    """Validate a single optional token count field.

    Rules:
    - None is preserved to represent an unavailable/missing count.
    - 0 is preserved to represent an explicitly reported zero.
    - Booleans (a subclass of int in Python), floats, strings, and other
      non-integer values raise TypeError.
    - Negative integers raise ValueError.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(
            f"{field_name} must be a non-negative int or None, got {type(value).__name__}."
        )
    if value < 0:
        raise ValueError(f"{field_name} must be >= 0, got {value}.")
    return value


def _validate_optional_bool(field_name: str, value: Any) -> bool | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise TypeError(
            f"{field_name} must be bool or None, got {type(value).__name__}."
        )
    return value


def _validate_optional_str(field_name: str, value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(
            f"{field_name} must be str or None, got {type(value).__name__}."
        )
    return value


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Raw reported token usage for a single model invocation.

    Attributes:
        input_tokens: Raw reported input token count, or None if unavailable.
        cache_read_tokens: Raw reported cache-read token count, or None if unavailable.
        output_tokens: Raw reported output token count, or None if unavailable.
        provider: Optional source identifier (e.g., "antigravity").
        input_includes_cache: Whether ``input_tokens`` already includes
            ``cache_read_tokens`` for this source. Leave as ``None`` when
            unknown rather than assuming one provider's convention globally.
    """

    input_tokens: int | None = None
    cache_read_tokens: int | None = None
    output_tokens: int | None = None
    provider: str | None = None
    input_includes_cache: bool | None = None

    def __post_init__(self) -> None:
        _validate_optional_token_count("input_tokens", self.input_tokens)
        _validate_optional_token_count("cache_read_tokens", self.cache_read_tokens)
        _validate_optional_token_count("output_tokens", self.output_tokens)
        _validate_optional_str("provider", self.provider)
        _validate_optional_bool("input_includes_cache", self.input_includes_cache)

    @property
    def has_any_counts(self) -> bool:
        """Return True if at least one raw token field is present (including 0)."""
        return (
            self.input_tokens is not None
            or self.cache_read_tokens is not None
            or self.output_tokens is not None
        )

    @property
    def effective_prompt_tokens(self) -> int | None:
        """Return total effective prompt tokens only when semantics are explicit.

        Returns None when:
        - ``input_includes_cache`` is None (unknown semantics), or
        - required raw counts are None (missing values are never treated as 0).
        """
        if self.input_includes_cache is None or self.input_tokens is None:
            return None
        if self.input_includes_cache:
            return self.input_tokens
        if self.cache_read_tokens is None:
            return None
        return self.input_tokens + self.cache_read_tokens

    @classmethod
    def from_mapping(
        cls,
        record: Mapping[str, Any],
        *,
        provider: str | None = None,
        input_includes_cache: bool | None = None,
    ) -> TokenUsage:
        """Build a TokenUsage instance from a JSON-like mapping.

        Missing keys map to ``None`` (distinct from reported ``0``). Invalid
        values raise ``TypeError`` or ``ValueError`` explicitly.
        """
        return cls(
            input_tokens=record.get("input_tokens"),
            cache_read_tokens=record.get("cache_read_tokens"),
            output_tokens=record.get("output_tokens"),
            provider=provider,
            input_includes_cache=input_includes_cache,
        )

    def to_dict(self) -> dict[str, int | str | bool | None]:
        """Return a JSON-serializable dictionary preserving raw values and None."""
        return {
            "input_tokens": self.input_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "output_tokens": self.output_tokens,
            "provider": self.provider,
            "input_includes_cache": self.input_includes_cache,
        }
