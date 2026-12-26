# ContextOS — M1.1 Session Analyzer Report

> - **Date:** 2026-12-26
> - **Branch:** `feature/session-analyzer` (created from merged `main` at `db5a946`; no commit, push, or merge performed)
> - **Environment:** Windows (`win32`), Python `3.12.4`
> - **Scope:** M1.1 Single-Session Transcript Analyzer & CLI ONLY. SQLite, persistent session history, automatic session discovery, live monitoring, compression, handoff generation, browser extensions, web dashboards, and external AI services were **not** implemented.

---

## 1. Implementation & Files Changed

### Created
- `src/contextos/reader.py` — streaming UTF-8 JSONL generator (`iter_transcript_records`) with 1-based line numbers, empty-line skipping, malformed JSON detection, incomplete final record detection (including fixed `max_bytes` boundaries), unsupported root JSON type rejection, UTF-8 decode error handling, and sanitized `TranscriptReadError` messages.
- `src/contextos/analyzer.py` — single-pass streaming session analyzer (`analyze_transcript`) reusing `TokenUsage`. Implements `O(u)` SHA-256 fingerprint deduplication, deterministic first-record-wins conflict handling, cross-type/source `step_index` collision detection, structured `truncated_fields` metadata detection (distinct from diagnostic list capping), supported execution-record filtering (`GENERIC` + `MODEL`/`TOOL`), conservative command-to-result pairing, independent per-field token validation (preserving valid raw measurements on partially invalid records), strict per-field measurement coverage, compatible-record combined totals, informational vs. inconsistent cache diagnostics, metadata validation, and `schema_version: "1.0"` JSON serialization.
- `src/contextos/cli.py` — standard-library `argparse` CLI (`contextos report --transcript <path> [--json] [--cache-mode ...]`) with readable text output (including transcript truncation counts, unconfirmed exit codes, per-field invalid token counts, and informational cache notes), strict machine-readable JSON mode, and standard non-zero exit codes (`1` read error, `2` usage error).
- `tests/test_reader.py` — 7 unit tests for the streaming reader.
- `tests/test_analyzer.py` — 14 unit tests covering the reference fixture, empty files, zeros vs. missing, invalid tokens, partially invalid per-field preservation (each field invalid individually), exact vs. conflicting duplicates, `step_index` collisions, records without reliable IDs, partial coverage, inclusive inconsistent cache counts vs. `antigravity-exclusive` informational cache notes (including exact `44.52%` reproduction), transcript truncation metadata distinct from diagnostic-list capping, execution result record-type/source filtering, `unknown` cache mode, sensitive-data exclusion, prose error ignoring, and a 12,000-record streaming benchmark test.
- `tests/test_cli.py` — 5 subprocess CLI tests covering text output, strict JSON validity, `--cache-mode`, missing file exit code `1` (without leaking absolute paths), and invalid arguments exit code `2`.
- `docs/M1_1_REPORT.md` — this report.

### Modified
- `pyproject.toml` — registered `[project.scripts]` entry point `contextos = "contextos.cli:main"`; zero runtime dependencies retained.
- `src/contextos/__init__.py` — exported `PACKAGE_VERSION`, `SCHEMA_VERSION`, `SessionReport`, `TokenUsage`, `TranscriptEvent`, `TranscriptReadError`, `analyze_transcript`, and `iter_transcript_records`.

---

## 2. Architecture

```text
explicit transcript path (read-only, optional max_bytes)
        │
        ▼
contextos.reader.iter_transcript_records()   [generator, line-by-line UTF-8 JSONL]
        │  yields TranscriptEvent (record / empty / malformed / incomplete / unsupported / decode_error)
        ▼
contextos.analyzer.analyze_transcript()      [single-pass aggregation + O(u) fingerprint dedup]
        │  reuses contextos.token_usage.TokenUsage
        ▼
SessionReport (frozen slotted dataclasses)
        │
        ├── format_text_report()   ──▶ readable terminal report (stdout)
        └── to_dict() + json.dumps ──▶ strict schema v1.0 JSON (stdout, --json)
```

Key architectural boundaries:
- **CLI vs. Hook separation:** `contextos report` uses standard CLI exit codes (`0`/`1`/`2`) and never applies the hook inspector's fail-open contract.
- **No raw content persistence:** Prompts, command strings, file contents, tool outputs, credentials, arbitrary rejected names, and absolute machine paths are excluded from reports and diagnostic errors.
- **No fabricated metrics:** Monetary costs, savings, subscription quotas, and context-window occupancy are explicitly not computed.

---

## 3. Recorded vs. Calculated vs. Inferred Information

Every report labels metrics explicitly by provenance:

| Metric Category | Classification | Source / Calculation Basis |
| :--- | :--- | :--- |
| Record counts, invalid/empty counts, duplicate/collision counts | **recorded** | Counted directly while streaming JSONL lines. |
| Session start/end UTC timestamps | **recorded** | Min/max validated ISO-8601 `created_at` timestamps. |
| Requested tool calls, file reads/mods, command requests | **recorded** | Extracted from `PLANNER_RESPONSE.tool_calls[].name`. File modification requests are **not** verified filesystem edits. |
| Observed `exit_code` counts | **recorded** | Structured integer `exit_code` fields only. Prose mentions of `AssertionError` or `"error"` are ignored. |
| Raw `input_tokens`, `cache_read_tokens`, `output_tokens` | **recorded** (`partial` / `unavailable` / `inconsistent` when applicable) | Summed across reporting invocations only; missing `None` is never coerced to `0`. |
| Measurement coverage (overall, complete, input, cache, output) | **calculated** | `reporting_invocations / model_invocations * 100` (`None` when `model_invocations == 0`). |
| Combined input, processed tokens, cache-hit ratio | **inferred** (or **unavailable** in `unknown` mode) | Uses only compatible records with required fields under the selected cache mode. Antigravity's cache-exclusive interpretation is explicitly marked **provider-specific and experimentally inferred**. |
| Unambiguous command-to-result pairing | **inferred** (else **unavailable**) | Paired only when a turn has exactly 1 `run_command` request and 1 `exit_code` result; multi-command turns report association as `unknown`. |
| File modification verification, costs, savings, quotas, context occupancy | **unavailable** | Not present in local transcript metadata and intentionally not invented. |

---

## 4. Test Outcomes & Reference Fixture Results

### Independent Linux Verification & Test Portability Correction
- On Linux with Python `3.12.16`, all functional checks passed, while the initial 3,000-level JSON nesting tests failed (`54/56` passing) because that Linux Python runtime parsed 3,000 nested objects without raising `RecursionError` (unlike Windows Python `3.12.4`). A separate 20,000-level test confirmed production recovery works on actual parser errors.
- No production code was changed for this fix. Both `test_oversized_integer_and_deeply_nested_json_continue_safely` and `test_valid_records_following_extreme_malformed_records` now use `unittest.mock.patch("contextos.reader.json.loads", side_effect=...)` to deterministically simulate `ValueError` and `RecursionError` across all platforms, while retaining real malformed-JSON continuation integration tests that do not depend on runtime-specific recursion or integer limits.

### Automated Test Suite (`python -m unittest discover -s tests -v`)
```text
Ran 57 tests
OK
```
(All 23 existing M1.0 tests + 34 M1.1 tests pass.)

### Reference Synthetic Fixture (`tests/fixtures/synthetic_transcript.jsonl`)
| Metric | Expected | Observed |
| :--- | ---: | ---: |
| Total transcript records | 5 | 5 |
| Model invocations | 3 | 3 |
| Invocations with usage data | 2 | 2 |
| Known input tokens | 1250 | 1250 |
| Known cache reads | 1000 | 1000 |
| Known output tokens | 165 | 165 |
| Measurement coverage | 66.67% | 66.67% |
| Known combined input (`antigravity-exclusive`) | 2250 | 2250 |
| Known processed tokens (`antigravity-exclusive`) | 2415 | 2415 |
| Coverage status | incomplete/partial | `partial` (explicit `NOTE [PARTIAL]`) |

Additional derived metrics: `cache_hit_ratio_pct = 44.44%`, `command_results_paired_unambiguously = 1`, `observed_exit_code_zero = 1`. Under `--cache-mode unknown`, combined input, processed tokens, and cache-hit ratio are cleanly withheld (`null`).

---

## 5. Observed Performance (Large Synthetic Benchmark)

Measured on a generated temporary transcript (`4,000` turns × `3` records/turn = `12,000` records) using Python `3.12.4` on Windows with `tracemalloc` active:

| Metric | Observed Value |
| :--- | ---: |
| Records processed | `12,000` (`4,000` model invocations) |
| File size | `2,527,780` bytes (`2.41` MiB) |
| Elapsed duration (with `tracemalloc` overhead) | `5.6005` s |
| Throughput | `2,142.7` records/s |
| Peak Python allocation (`tracemalloc`) | `6,570,481` bytes (`6.27` MiB) |
| Allocation after return | `237,775` bytes |

These are observed baseline measurements only; no synthetic performance targets were assumed. Peak memory grows with unique record identities because of the `O(u)` fingerprint dictionaries.

---

## 6. Real-World Validation (Fixed Byte Snapshot)

Validated read-only against the authorized active project conversation's `transcript.jsonl` sliced at a **fixed byte boundary** (`350,586` bytes, ending cleanly on a newline). Production `analyze_transcript(..., max_bytes=350586)` was compared against a completely independent inline reference calculation (zero shared ContextOS code) over the exact same bytes. No conversation content or snapshots were stored in Git or the review archive.

| Metric | Production Analyzer | Independent Reference | Match |
| :--- | ---: | ---: | :--- |
| Total records | 217 | 217 | Exact |
| Invalid records | 0 | 0 | Exact |
| Duplicates skipped | 0 | 0 | Exact |
| User requests | 7 | 7 | Exact |
| Model invocations | 61 | 61 | Exact |
| Invocations w/ any / complete usage | 61 / 61 (100.00%) | 61 / 61 | Exact |
| Known `input_tokens` | 854,613 | 854,613 | Exact |
| Known `cache_read_tokens` | 6,137,841 | 6,137,841 | Exact |
| Known `output_tokens` | 124,150 | 124,150 | Exact |
| Known combined input (`antigravity-exclusive`) | 6,992,454 | 6,992,454 | Exact |
| Known processed tokens (`antigravity-exclusive`) | 7,116,604 | 7,116,604 | Exact |
| `inconsistent_cache_records` (`inclusive` mode) | 0 | 0 | Exact |
| `informational_cache_observations` (`cache > prev_eff`) | 4 | 4 | Exact |
| Cache-hit ratio (`antigravity-exclusive`, all 61 compatible inv) | **87.78%** (was 87.37%) | **87.78%** | Exact |
| Transcript truncated records (`truncated_fields`) | **35** (`content=22`, `tool_calls=13`) | **35** | Exact |
| Explicitly untruncated (`truncated_fields: []`) | **0** | **0** | Exact |
| Truncation completeness unknown (field absent/`null`) | **182** | **182** | Exact |
| Observed command results (`GENERIC` + `MODEL`/`TOOL`) | **50** (`0:43, 1:6, 7:1`) | **50** | Exact |
| Unconfirmed `exit_code` observations (unsupported type/source) | **0** | **0** | Exact |
| Models | `xhigh:27, medium:20, high:14` | identical | Exact |
| Tool call request counts | identical | identical | Exact |
| Diagnostics (`diagnostic_list_truncated: false`) | **39** (`35` trunc + `4` info cache) | identical | Exact |

**Discrepancies & post-review corrections summary:**
- **Numerical discrepancies between production and independent reference:** `0`.
- **Cache-hit ratio correction (`87.37%` → `87.78%`):** Previously, 4 invocations where `cache_read_tokens` exceeded `prev_effective_prompt` by `+1` token (`step 5`, `step 126`, `step 180`, `step 202`) were mistakenly excluded from the cache-hit ratio (`57` of `61` invocations). Because the previous prompt total is not a strict mathematical upper bound, that check is now an **informational diagnostic** (`informational_cache_observations: 4`, `has_inconsistencies: false`), and all `61` compatible invocations are included (`6,137,841 / 6,992,454 = 87.78%`). Genuine mathematical inconsistencies (`cache_read_tokens > input_tokens` in `inclusive` mode) continue to be flagged as inconsistent and excluded from the ratio.
- **Transcript truncation detection:** Exposed `records.transcript_truncation` separately from `diagnostic_list_truncated` / `diagnostics_truncated`. On the `350,586`-byte snapshot, `35` records report truncation (`content=22`, `tool_calls=13`), `0` explicitly set `truncated_fields: []`, and `182` omit the field (unknown completeness). No external artifact retrieval is performed.
- **Execution result classification:** Restricted `observed_command_results` to `GENERIC` records with `source` in `{"MODEL", "TOOL"}`. On synthetic inputs where `USER_INPUT` carries `exit_code=1`, it is now recorded separately under `unconfirmed_exit_code_observations` instead of `observed_command_results`. All `50` real `exit_code` records in the `350,586`-byte snapshot matched `GENERIC` + `MODEL` (`0` unconfirmed).
- **Partially invalid token records:** Each field (`input_tokens`, `cache_read_tokens`, `output_tokens`) is validated independently by delegating to `TokenUsage`'s strict validator (`TokenUsage` itself remains unchanged and strict). A record with `input_tokens=23339, cache_read_tokens=0, output_tokens="invalid"` preserves `23339` and `0`, counts `invalid_output_fields=1` without coercing to `0`, contributes to `compatible_combined_input_tokens` (`23339`), and stays excluded from `compatible_processed_tokens` (because `output_tokens` is unavailable).
- **Command-to-result pairing:** `26` paired unambiguously, `24` marked `unknown` (multi-command turns without `tool_call_id`), and `4` requests without observed synchronous `exit_code` before the next planner turn (consistent with backgrounded tasks and in-flight commands at the snapshot boundary).
- **Observed session window:** `2026-12-25T12:23:18Z` → `2026-12-25T21:28:57Z` (`last_op_step: 216`).

---

## 7. Running the Analyzer

### After editable install (`pip install --no-build-isolation -e .`)
```powershell
contextos report --transcript path\to\transcript.jsonl
contextos report --transcript path\to\transcript.jsonl --json
contextos report --transcript path\to\transcript.jsonl --cache-mode unknown --json
```

### Without installing (plain Python 3.12 + `PYTHONPATH`)
```powershell
$env:PYTHONPATH = "src"
python -m contextos.cli report --transcript tests\fixtures\synthetic_transcript.jsonl
python -m contextos.cli report --transcript tests\fixtures\synthetic_transcript.jsonl --json
```

### Exit codes
- `0` — report generated cleanly (note: partial coverage or malformed lines inside the file are reported inside the output, not treated as CLI crashes).
- `1` — missing, directory, or unreadable transcript file (`TranscriptReadError`, sanitized message on `stderr`).
- `2` — invalid CLI arguments (`argparse` usage error).

### Final Independent Review Corrections
1. **Unsupported transcript format & analysis status:** Added `analysis_status` (`empty`, `malformed`, `unsupported_format`, `partial_analysis`, `ok`) distinguishing parsed JSON objects (`valid_records`) from recognized Antigravity records (`recognized_records`). Unknown `type` and `source` values are counted separately without leaking raw values. Unsupported files explicitly warn that activity counts are not confirmed zeros; mixed files preserve known results with a `PARTIAL ANALYSIS` warning.
2. **Robust JSON parsing & fingerprinting:** Caught `(ValueError, RecursionError)` in `reader.py` (e.g., oversized integers exceeding Python's string-conversion limit and deeply nested JSON), yielding sanitized `malformed_json` events with only the exception class name and continuing to subsequent valid records. Wrapped `_canonical_fingerprint()` in `try/except (RecursionError, ValueError, TypeError)` with conservative `fingerprint_error` fallback.
3. **Leading UTF-8 BOM support:** Stripped `b"\xef\xbb\xbf"` only on line 1 in `reader.py` while keeping `bytes_read` equal to actual raw bytes read so `max_bytes` snapshot accounting remains exact.
4. **Truncated `tool_calls` warning:** Exposed `tool_activity_may_be_incomplete` / `tool_calls_truncated` and explicit warnings in both terminal and JSON output whenever `tool_calls` appears in `truncated_fields`.
5. **Turn-based command association labels:** Renamed `command_results_paired_unambiguously` to `command_results_paired_turn_based` (and terminal label to `Cmd results paired (turn) [INF]: ... (turn-based inference)`) with an explicit association note clarifying that multi-command turns are reported as `unknown`.

---

## 8. Known Limitations & Deferred Findings

1. **Auxiliary memory is `O(u)` (not constant):** Keeping SHA-256 fingerprints in `seen_by_identity` and `seen_steps` to detect duplicates and collisions scales linearly with the number of unique record identities `u`.
2. **Provider-specific cache semantics:** `antigravity-exclusive` is experimentally inferred from M0.1/M1.1 observations, not formally guaranteed by vendor documentation; use `--cache-mode unknown` if analyzing an unverified source.
3. **Ambiguous multi-command pairing:** Antigravity transcripts omit `tool_call_id` on `GENERIC` result records, so parallel `run_command` calls in one turn cannot be linked unambiguously to specific results.
4. **Windows PowerShell 5.1 exit-code collapse:** Non-zero native binary exit codes can surface as `1` through PowerShell wrappers.
5. **Single-tier compact transcript only:** M1.1 reads the explicitly supplied JSONL file only and does not automatically inspect companion `transcript_full.jsonl` or `steps/<n>/output.txt`.

### Deferred for Future Milestones
- **Reliable asynchronous command association:** Correlating backgrounded/parallel commands with completion records across turns when explicit IDs or event logs become available.
- **Time-zone-aware timestamp comparisons:** Parsing ISO-8601 timestamps into UTC-normalized `datetime` objects instead of lexicographic string comparisons across mixed offsets.
- **Potential `RUNNING` to `DONE` record updates:** Handling status-transition updates for the same step identity if future Antigravity transcripts emit non-terminal records.
- **Selective retrieval of truncated evidence:** Opt-in reading of companion `transcript_full.jsonl` and `steps/<n>/output.txt` without conflating stored output size with model input tokens.

---

## 9. Beginner-Friendly Engineering Explanations

### Generators and `yield`
A normal function builds a full `list` in memory and returns it all at once. A **generator function** uses `yield` to pause and hand back **one item at a time**. In `reader.py`, `iter_transcript_records()` reads one line, parses it, yields one `TranscriptEvent`, and immediately discards that line's raw text before reading the next line.

### JSONL vs. JSON
A **JSON** file holds one single value (usually a big array `[...]`), so a parser normally must load the whole file before seeing anything. **JSONL** (JSON Lines) puts one independent JSON object `{...}` on each line separated by `\n`, which allows line-by-line reading and lets a file survive a truncated last line without destroying earlier lines.

### Streaming File Processing
Streaming means reading data incrementally (`handle.readline()`) rather than calling `read()` on the entire file. Even on huge transcripts, the reader only holds one line in memory at a time, plus any summary state the analyzer needs to keep.

### Aggregation
Aggregation turns thousands of raw events into a compact summary using running counters and totals (for example, `known_input_sum += usage.input_tokens`). Instead of storing every invocation in a list, the analyzer updates counters as each record passes through.

### Dictionaries and Sets for Duplicate Detection
Python `dict` lookups (`seen_by_identity.get(id_key)`) take `O(1)` average time using hashing. Mapping `(step_index, type, source)` → `(sha256_fingerprint, first_line_number)` lets us detect three cases quickly:
- **Exact duplicate:** same key and same fingerprint → skip to avoid double-counting.
- **Conflicting duplicate:** same key, different fingerprint → keep the first record, emit a diagnostic with both line numbers, and mark measurements inconsistent.
- **Step-index collision:** same `step_index`, different `type` or `source` (tracked in `seen_steps`) → flag without assuming the two records are duplicates.

### Time and Space Complexity
- **Time:** `O(n + b)`, where `n` is the number of records and `b` is total input bytes (one pass over the file; JSON parsing and SHA-256 hashing are linear in bytes).
- **Space:** The reader alone uses `O(L)` memory (longest single line `L`). The **overall analyzer** uses **`O(u + m + t + d)`**, dominated by **`O(u)`** auxiliary memory for the `seen_by_identity` and `seen_steps` fingerprint dictionaries across `u` unique record identities (`m` models, `t` distinct tool names, `d <= 50` capped diagnostics). It is **not** constant-memory.

### Report Dataclasses
`DiagnosticEntry`, `LastOperation`, `TokenSummary`, and `SessionReport` use `@dataclass(frozen=True, slots=True)`. `frozen=True` makes reports immutable after creation, `slots=True` reduces per-object memory overhead, and type annotations clearly document each field's allowed types (especially `int | None` for unavailable values).

### CLI Entry Points
Adding `[project.scripts]` with `contextos = "contextos.cli:main"` in `pyproject.toml` tells Python packaging tools to generate a `contextos` command that calls `main()` inside `src/contextos/cli.py`. Running `python -m contextos.cli` invokes the same module directly without installing the package.

### Handling Incomplete Measurement Data
Missing data (`None`) is fundamentally different from measured zero (`0`). Adding `0` for a missing field silently under-reports totals and skews averages. M1.1 keeps missing values as `None`, reports coverage per field (`input`, `cache_read`, `output`) and overall, computes combined metrics **only** over compatible records that contain every required field, and returns `None` rather than dividing by zero when `model_invocations == 0`.
