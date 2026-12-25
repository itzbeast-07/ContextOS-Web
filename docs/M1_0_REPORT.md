# ContextOS — M1.0 Engineering Foundation Report

> - **Date:** 2026-12-26
> - **Branch:** `fix/m1-foundation` (branched from `main`; no history rewritten, no push/merge performed)
> - **Environment:** Windows (`win32`), Python `3.12.4`
> - **Scope:** M1.0 Engineering Foundation ONLY. SQLite, persistent session registry, live monitoring, full session analyzer, handoff generator, compression, dashboard, browser extension, MCP server, and external AI services were **not** implemented.

---

## 1. Files Created, Modified, Renamed, and Untracked

### Created
- `pyproject.toml` — minimal PEP 621 Python 3.12 package configuration (`src/` layout, zero runtime dependencies)
- `src/contextos/__init__.py` — package entry exporting `TokenUsage` and `__version__`
- `src/contextos/token_usage.py` — strict, provider-neutral `TokenUsage` dataclass
- `tests/fixtures/synthetic_transcript.jsonl` — sanitized synthetic JSONL transcript fixture (explicitly allowed by `.gitignore`)
- `tests/test_hook_inspector.py` — automated `unittest` suite for hook inspection, privacy, isolation, and fail-open behavior
- `tests/test_token_usage.py` — automated `unittest` suite for `TokenUsage` validation and semantics
- `docs/M1_0_REPORT.md` — this report

### Modified
- `.gitignore` — preserves existing rules and adds `!tests/fixtures/*.jsonl`, `.contextos/`, `.agents/hooks.json`, and SQLite/DB ignores (`*.db`, `*.db-wal`, `*.db-shm`, `*.sqlite`, `*.sqlite3`, `*.egg-info/`, `build/`, `dist/`)
- `hooks.example.json` — replaced local user/workspace paths with quoted placeholders (`"<PYTHON_3_12_EXE>" "<PROJECT_ROOT>/inspector/hook_inspector.py"`) to support Windows paths containing spaces
- `inspector/hook_inspector.py` — replaced recursive field-name-only logging with strict path-aware metadata extraction; removed full `process_cwd` / raw path logging; added `--log-path` and `CONTEXTOS_HOOK_LOG_PATH` override while preserving the existing working entry point
- `scripts/validate_m01.py` — removed hardcoded conversation ID, hardcoded workspace marker, and sibling-directory scanning; now requires explicit `--transcript` CLI input (with optional `--full-transcript` and `--steps-dir`)
- `scripts/test_inspector_stdin.py` — switched to `tempfile.TemporaryDirectory()`, realistic live-style `toolCall.name` / `result` / `error` payloads, and explicit log-content assertions
- `docs/M0_REPORT.md` — redacted username, workspace paths, and ID hashes while preserving all technical findings
- `docs/M0_1_REPORT.md` — redacted workspace paths and ID hashes while preserving all technical findings

### Renamed / Untracked
- `git mv test_workspace/test_math.py test_workspace/demo_math_checks.py` — separates the intentionally failing demo check from standard `unittest` discovery
- `git rm --cached .agents/hooks.json` — removes machine-specific hook config from Git tracking while keeping the local working copy active on disk

---

## 2. Problems Corrected

1. **Privacy & arbitrary key leakage:** Replaced recursive `summarize_schema()` and field-name-only `SAFE_SCALAR_KEYS` with explicit path-aware extraction (`extract_allowed_metadata()`). Unknown top-level key names and arbitrary nested keys/values are never written to disk (counts only).
2. **Machine-specific path exposure:** Removed `process_cwd`, raw `cwd`, raw `workspacePaths`, raw `artifactDirectoryPath`, and raw transcript directories from hook logs. Only safe booleans/counts and known transcript filenames (`transcript.jsonl`, `transcript_full.jsonl`, or `<other>`) are recorded.
3. **Hardcoded diagnostics & cross-session scanning:** Removed the hardcoded conversation UUID, hardcoded workspace marker, and `%USERPROFILE%\.gemini\antigravity\brain\` sibling scanning from `scripts/validate_m01.py`.
4. **Live-log contamination during testing:** `scripts/test_inspector_stdin.py` and `tests/test_hook_inspector.py` now redirect output via `CONTEXTOS_HOOK_LOG_PATH` / `--log-path` into isolated `tempfile.TemporaryDirectory()` directories and assert synthetic secrets and private markers are absent from logs.
5. **Windows quoting & Git hygiene:** `hooks.example.json` quotes both executable and script paths to handle spaces on Windows. `.agents/hooks.json` is untracked and ignored; `tests/fixtures/*.jsonl` is explicitly un-ignored while runtime `*.jsonl` logs remain ignored.
6. **Live hook schema bug (bonus verification):** Switching to `toolCall.name`, `result`, `error`, and `transcriptPath` basename confirmed live under M1.0 (`inspector_version: "m1.0-0.2.0"`). Notably, the live hook payload's `transcriptPath` was experimentally confirmed to point to **`transcript_full.jsonl`** (previously only inferred in M0.1).
7. **Historical documentation redaction:** Verified zero remaining occurrences of the local username, local workspace paths, real conversation UUID, or prior conversation ID hashes across all 17 tracked and non-ignored files.

---

## 3. Automated Test & Verification Results

### `python -m unittest discover -s tests -v`
```text
Ran 23 tests in 10.786s

OK
```
Covered cases (all passing):
- `TestHookInspector` (15 tests): valid live-style payload, empty stdin, invalid JSON, unexpected root JSON type, nested sensitive values and arbitrary nested/top-level key exclusion, synthetic API secret redaction and absence, missing optional fields, logging failure fail-open (log path pointing to a directory), CLI `--log-path` override without package installation, rejection of path-like and free-form identifiers (including `C:/Users/...`, `email=...`, custom event names, and arbitrary transcript suffixes), preservation of legitimate model/tool names, rejection of oversized/`..`/trailing-newline/secret identifiers, malformed CLI argument fail-open (`--log-path` missing value, blank `--log-path`, unknown flags, unexpected positional args) without writing logs, preserved `--help` exit `0` output, transcript suffix case/empty/null-byte handling, plus per-test marker isolation check against live `logs/hook_events.jsonl`.
- `TestTokenUsage` (8 tests): raw count preservation, missing counts (`None`), zero counts (`0`) distinct from missing, provider-neutral cache semantics (`input_includes_cache=None/True/False`), rejection of negative ints, rejection of booleans/floats/strings/containers, rejection of invalid metadata types, and `from_mapping()` / `to_dict()` against `tests/fixtures/synthetic_transcript.jsonl`.

### `python scripts/test_inspector_stdin.py`
```text
[post_tool_use_live_style] exit=0 stdout='{}' stderr='' pass=True
[secret_redaction_check] exit=0 stdout='{}' stderr='' pass=True
[invalid_json_fail_open] exit=0 stdout='{}' stderr='' pass=True
[empty_stdin_fail_open] exit=0 stdout='{}' stderr='' pass=True
[log_verification] All isolated log assertions passed.
```

### `python scripts/validate_m01.py --transcript tests/fixtures/synthetic_transcript.jsonl`
Exited `0`; parsed 5 records (1 `USER_INPUT`, 3 `PLANNER_RESPONSE`, 1 `GENERIC`), monotonic `step_index`, 0 invalid JSON lines, and `null` tokens cleanly preserved on the record without token metadata.

### `.gitignore` Verification (`git check-ignore -v`)
- `tests/fixtures/synthetic_transcript.jsonl` → matched negation rule `!tests/fixtures/*.jsonl` (trackable by Git)
- `logs/hook_events.jsonl` → ignored (`logs/`)
- `random.jsonl` → ignored (`*.jsonl`)
- `.contextos/state.json` → ignored (`.contextos/`)
- `.agents/hooks.json` → ignored (`.agents/hooks.json`)
- `local.sqlite3` → ignored (`*.sqlite3`)
- `__pycache__/`, `.venv/`, `.env` → ignored

---

## 4. Installation Instructions

### Plain hook execution (no install, no virtual environment required)
The hook runs directly with Python 3.12 standard library only:
```json
{
  "contextos-hook-inspector": {
    "enabled": true,
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "\"C:/Path With Spaces/python.exe\" \"C:/Path With Spaces/ContextOS/inspector/hook_inspector.py\"",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```
Copy `hooks.example.json` to `.agents/hooks.json` (which is ignored by Git) and replace `<PYTHON_3_12_EXE>` and `<PROJECT_ROOT>`. Open a new Antigravity conversation to activate changes.

### Local package development (optional)
```powershell
python -m pip install --no-build-isolation -e .
```
Or run tests directly with standard library `unittest` without installing:
```powershell
python -m unittest discover -s tests -v
```

---

## 5. Concepts & Design Explanations

### Python Package Structure (`pyproject.toml` + `src/contextos/`)
Using a `src/` layout separates production library code (`src/contextos/`) from diagnostic/experimental scripts (`inspector/`, `scripts/`) and tests (`tests/`). It prevents accidental imports from the repository root and matches modern PEP 621 Python packaging standards without adding external dependencies.

### Dataclasses & Type Annotations (`TokenUsage`)
`TokenUsage` uses `@dataclass(frozen=True, slots=True)` so instances are immutable value objects with explicit fields, low memory overhead, and clear type hints (`int | None`, `bool | None`, `str | None`). In Python, `bool` is a subclass of `int`, so `__post_init__` explicitly rejects `isinstance(value, bool)` alongside floats, strings, and negative integers. Crucially, `None` means "not reported / unavailable" while `0` means "explicitly reported zero." `effective_prompt_tokens` returns `None` whenever `input_includes_cache` is `None` or a required count is missing, avoiding unsafe cross-provider assumptions.

### Path-Aware Allowlists & Identifier Validation (`m1.0-0.2.1`)
A field-name-only allowlist (like checking `if key in SAFE_KEYS`) can accidentally match an identically named key nested inside untrusted tool arguments or output. A **path-aware allowlist** checks the exact structural location (for example, `toolCall.name`, not any key named `name` anywhere in the JSON tree), hashes identifiers, counts keys inside `toolCall.args` instead of recording their names, and ignores every unknown key and value completely.

Validation guarantees differ explicitly by field:
- **Closed allowlists (exact match only):**
  - `hookEventName` → `ALLOWED_HOOK_EVENT_NAMES` (`PostToolUse` verified live; remaining entries are standard lifecycle event names). Unrecognized values are recorded as `{"rejected": True, "reason": "unrecognized_event", "len_chars": ...}` without raw text.
  - `transcriptPath.file_name` → `{"transcript.jsonl", "transcript_full.jsonl"}` else `"<other>"`.
  - `transcriptPath.suffix` → `{".jsonl"}` (lowercased) or `""`, else `"<other>"`.
- **Format-validated single-token identifiers (not a closed vendor registry):**
  - `modelName` → `re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value)`.
  - `toolCall.name` → `re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,79}", value)`.
  - Both reject `SECRET_PATTERN` matches (`redacted: True`), values longer than 80 chars (`too_long`), path-like strings containing `/`, `\`, `:`, or `..` (`path_like`), and free-form strings containing `=`, `@`, whitespace, or trailing newlines (`invalid_format`). Because legitimate model and tool names vary across vendors, a syntactically valid single-token non-secret string that passes these rules can still be accepted.

### Test Isolation
Diagnostic tests must never pollute live logs. Both `tests/test_hook_inspector.py` and `scripts/test_inspector_stdin.py` create a fresh `tempfile.TemporaryDirectory()` per run and pass its log path via `CONTEXTOS_HOOK_LOG_PATH` (or `--log-path`). Tests also assert that per-test synthetic conversation ID hashes and markers never appear in `logs/hook_events.jsonl`, which works reliably even when a live Antigravity `PostToolUse` hook is concurrently appending real events in the background.

### Fail-Open Behavior & CLI Argument Handling
A hook observer must never break the coding agent it monitors. `inspector/hook_inspector.py` uses `_FailOpenArgumentParser` (an `argparse.ArgumentParser` subclass whose `error()` raises `_ArgumentParseError(Exception)` instead of `SystemExit(2)`). Malformed flags (`--log-path` missing value, blank `--log-path`, unknown options, unexpected positional arguments) are caught by `except Exception:` in `main()`, emit `{}\n` with empty `stderr`, exit `0`, and write nothing to logs. `main()` intentionally does **not** catch `BaseException`, so `--help` (`SystemExit(0)`) and `KeyboardInterrupt` propagate normally.

---

## 6. Post-Review Corrections (`m1.0-0.2.1`)

Two edge cases from independent Python 3.12.16 review were resolved on `fix/m1-foundation`:
1. **Metadata validation tightened:** Replaced permissive `_safe_identifier()` with `_validate_hook_event_name()` (closed allowlist) and `_validate_identifier()` (strict `fullmatch` regex + path-like/traversal/length/secret rejection). Restricted `transcriptPath.suffix` to `.jsonl` (or `""`), mapping all others to `"<other>"`. Caught `ValueError` alongside `OSError` in `_summarize_transcript_path()` (e.g., null bytes). Added regression tests reproducing `modelName: "C:/Users/PRIVATE_MARKER/demo"` and `toolCall.name: "email=PRIVATE_NAME"`.
2. **Malformed CLI arguments fail open:** Added `_FailOpenArgumentParser` + `_ArgumentParseError` (and blank `--log-path` check) so incomplete/unknown flags emit `{}\n` and exit `0` without catching `BaseException` and while preserving `--help`.
3. **Live Windows hook check:** Verified `inspector_version: "m1.0-0.2.1"` firing live (`4` records in `logs/hook_events.jsonl`; `modelName: "gemini-helium-xhigh"`, `toolCall.name: "update_steps"`, `hookEventName: "PostToolUse"`, `transcriptPath.file_name: "transcript_full.jsonl"`, `suffix: ".jsonl"`). Verified zero synthetic test markers exist in `logs/hook_events.jsonl`.
4. **Historical Git commit audit (no secrets displayed):** Audited both commits (`c8c71ec`, `f91db69`). `c8c71ec` is clean. `f91db69` contains no real credentials — only tracked `.agents/hooks.json`, machine/workspace paths in `hooks.example.json` / docs / `validate_m01.py`, and the synthetic `sk-...` test string + dummy UUID in `scripts/test_inspector_stdin.py` (plus one conversation UUID in `scripts/validate_m01.py`). All of these are removed/redacted in the current working tree on `fix/m1-foundation`; commit history was not rewritten.

---

## 7. Outstanding Limitations

1. **No file locking on concurrent hook appends:** Parallel tool calls can spawn multiple `hook_inspector.py` subprocesses simultaneously. Small JSON lines append safely in practice, but a future writer should add explicit locking or atomic per-event files.
2. **Windows PowerShell 5.1 exit-code collapse:** As documented in M0.1, native external binaries' non-zero exit codes collapse to `1` through PowerShell 5.1 wrappers unless `$LASTEXITCODE` is emitted explicitly.
3. **Provider-specific token accounting:** `TokenUsage` does not guess `input_includes_cache`; callers must supply it explicitly based on verified source semantics.
4. **Prior commit `f91db69` retains pre-redaction files:** Because Git history was not rewritten, `.agents/hooks.json`, machine paths, and the prior session UUID remain in commit `f91db69` until a separate history-rewrite decision is explicitly approved.
5. **Single-token identifier heuristic:** `modelName` and `toolCall.name` validate format rather than matching a closed vendor registry, so a syntactically valid non-secret single-token string could still be logged.
6. **No live `logs/` index yet:** Cross-session recovery inside an agent sandbox remains deferred until a later milestone introduces a workspace-local session index.

---

## 8. How M1.1 Will Read an Individual Transcript

In M1.1, the single-session analyzer will accept an explicit transcript file path (no directory scanning) and read it line by line as JSONL in read-only mode:
1. Parse each valid record ordered by `step_index` (tolerating any incomplete trailing line safely).
2. Convert `PLANNER_RESPONSE` token fields via `TokenUsage.from_mapping(record, provider="antigravity", input_includes_cache=False)` so raw counts and unavailable values are preserved accurately without inventing costs.
3. Resolve truncated `USER_INPUT`, `read_file`, and `tool_calls` content from the companion `transcript_full.jsonl` when `truncated_fields` is present, and optionally consult `steps/<n>/output.txt` for full large `run_command` outputs (without conflating stored file size with model input size).
4. Extract recorded operations, modified files, command results, and latest observable state with `step_index` citations for the evidence-backed handoff output.
