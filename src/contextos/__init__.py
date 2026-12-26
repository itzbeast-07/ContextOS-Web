"""ContextOS: Local, evidence-backed AI session analyzer package."""

from contextos.analyzer import PACKAGE_VERSION, SCHEMA_VERSION, SessionReport, analyze_transcript
from contextos.reader import TranscriptEvent, TranscriptReadError, iter_transcript_records
from contextos.token_usage import TokenUsage

__all__ = [
    "PACKAGE_VERSION",
    "SCHEMA_VERSION",
    "SessionReport",
    "TokenUsage",
    "TranscriptEvent",
    "TranscriptReadError",
    "analyze_transcript",
    "iter_transcript_records",
    "__version__",
]
__version__ = PACKAGE_VERSION
