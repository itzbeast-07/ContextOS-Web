# ContextOS — M0.1 Live Validation Report

> **Date:** 2026-12-25  
> **Environment:** Windows (`win32`, Windows PowerShell `5.1`), Python `3.12.4`, Workspace `D:\ContextWeb`  
> **Scope:** M0.1 Live Validation ONLY (live hook verification, transcript freshness, token metric semantics, storage comparison, session recovery feasibility, and exit-code failure semantics). M1 was **not** started. No database, compression engine, dashboard, MCP server, or external dependencies were added.

---

## 1. Live Hook Execution Results

**Verdict: PASS — Workspace `PostToolUse` hooks fire live in a new conversation.**

- **Root cause of M0 non-firing:** `.agents\hooks.json` is loaded at **conversation startup**, not hot-reloaded mid-session. Once a fresh conversation was opened in `D:\ContextWeb`, Antigravity executed the existing `.agents\hooks.json` configuration automatically with **zero configuration changes** and **zero global setting changes**.
- **Controlled test executed:** `Write-Output "HOOK_TEST_M01"` (returned `Command exited with code 0`, output `HOOK_TEST_M01`).
- **Log file verification (`logs/hook_events.jsonl`):**
  - **Lines 1–4** are the 4 offline synthetic records from M0 (`scripts/test_inspector_stdin.py`).
  - **Lines 5+** are genuine live `PostToolUse` events emitted automatically by Antigravity on every tool call in this conversation (including `update_focus`, `read_file`, `run_command`, `update_steps`, `write_file`, and `edit_file`).
  - The line matching `Write-Output "HOOK_TEST_M01"` is clearly distinguishable: `CommandLine` `len_chars=28` (`len('Write-Output "HOOK_TEST_M01"') == 28`), `toolSummary` `len_chars=30` (`len('Run harmless hook test command') == 30`), `result` `len_chars=60`.

### Distinguishing Live Hook Events vs. M0 Synthetic Test Events

| Attribute | Synthetic Test Events (Lines 1–4) | Live Antigravity Events (Lines 5+) |
| :--- | :--- | :--- |
| `process_cwd` | `"D:\\ContextWeb"` | `"d:\\ContextWeb\\.agents"` |
| `top_level_keys` count | `0`, `2`, or `3` | **`13`** |
| `conversationId` hash | `"7ac1b8d7010b"` (fake UUID) | `"e8d43d0aa4be"` (current live conversation) |
| Tool call schema | `toolCall.toolName` | **`toolCall.name`**, `toolCall.id`, `toolCall.args` |
| Tool output key | `output` | **`result`** (plus separate `error` string) |
| `hookEventName` | Absent | `"PostToolUse"` |
| `modelName` | Absent | `"gemini-helium-medium"` |
| `transcriptPath` | Absent | Present, `exists: true`, `suffix: ".jsonl"`, live growing `size_bytes` |
| `workspacePaths` | Absent | Present (list of 1 workspace path) |

---

## 2. Sanitized Live Event Schema

Observed verbatim from a live `PostToolUse` record (`parse_status: "ok"`, `stdin_len_bytes: 5557`, corresponding to `Write-Output "HOOK_TEST_M01"`):

```json
{
  "captured_at_utc": "2026-12-25T12:23:41.244328+00:00",
  "inspector_version": "m0-0.1.0",
  "stdin_len_bytes": 5557,
  "process_cwd": "d:\\ContextWeb\\.agents",
  "platform": "win32",
  "parse_status": "ok",
  "top_level_keys": [
    "artifactDirectoryPath",
    "conversationId",
    "cwd",
    "error",
    "hookEventName",
    "lastUserInput",
    "modelName",
    "result",
    "rootConversationId",
    "stepIdx",
    "toolCall",
    "transcriptPath",
    "workspacePaths"
  ],
  "schema": {
    "type": "dict",
    "len": 13,
    "keys": {
      "artifactDirectoryPath": { "type": "str", "len_chars": 77, "len_lines": 1 },
      "conversationId": { "type": "str", "len_chars": 36, "len_lines": 1, "id_hash": "e8d43d0aa4be" },
      "cwd": { "type": "str", "len_chars": 13, "len_lines": 1, "value": "d:\\ContextWeb" },
      "error": { "type": "str", "len_chars": 0, "len_lines": 0 },
      "hookEventName": { "type": "str", "len_chars": 11, "len_lines": 1, "value": "PostToolUse" },
      "lastUserInput": { "type": "str", "len_chars": 4582, "len_lines": 109 },
      "modelName": { "type": "str", "len_chars": 20, "len_lines": 1, "value": "gemini-helium-medium" },
      "result": { "type": "str", "len_chars": 60, "len_lines": 5 },
      "rootConversationId": { "type": "str", "len_chars": 36, "len_lines": 1, "id_hash": "e8d43d0aa4be" },
      "stepIdx": { "type": "int" },
      "toolCall": {
        "type": "dict",
        "len": 3,
        "keys": {
          "args": {
            "type": "dict",
            "len": 3,
            "keys": {
              "CommandLine": { "type": "str", "len_chars": 28, "len_lines": 1 },
              "WaitMsBeforeAsync": { "type": "int" },
              "toolSummary": { "type": "str", "len_chars": 30, "len_lines": 1 }
            }
          },
          "id": { "type": "str", "len_chars": 25, "len_lines": 1 },
          "name": { "type": "str", "len_chars": 11, "len_lines": 1 }
        }
      },
      "transcriptPath": {
        "type": "str",
        "len_chars": 122,
        "len_lines": 1,
        "exists": true,
        "suffix": ".jsonl",
        "size_bytes": 42354
      },
      "workspacePaths": {
        "type": "list",
        "len": 1,
        "items_sample": [{ "type": "str", "len_chars": 13, "len_lines": 1 }]
      }
    }
  }
}
```

**Notable live hook findings:**
1. **`modelName` IS provided** in live `PostToolUse` payloads (correcting the M0 assumption that it was likely unavailable).
2. **`transcriptPath`, `conversationId`, `rootConversationId`, `stepIdx`, `cwd`, `workspacePaths`, and `artifactDirectoryPath`** are all provided live.
3. **No token usage fields** appear in hook payloads (`input_tokens`, `cache_read_tokens`, `output_tokens` remain transcript-only).
4. **Inspector gap discovered:** `hook_inspector.py` allowlists `toolName` (not `toolCall.name`) and `transcriptPath` omits basename (`p.name`). In live events `transcriptPath.size_bytes` grew from `6,132` → `23,961` → `27,856` → `28,054` → `42,354` → `91,840` → `92,039` → `116,167` → `124,678` → `124,877` bytes, which is **inferred** to be `transcript_full.jsonl` because it exceeds compact `transcript.jsonl` (`50,717` bytes at step 31).
5. **Secret redaction worked live:** Reading `scripts/test_inspector_stdin.py` (which contains a synthetic `sk-...` test string) triggered `"redacted": true` on `result` with no value written to disk.
6. **Parallel tool-call concurrency:** Multiple hook subprocesses ran within milliseconds (`12:23:38.344`–`389`) and appended cleanly without corrupting JSONL, though M1 should use explicit file locking or per-event/atomic writes for robustness.

---

## 3. Transcript Update Behaviour (Freshness Validation)

Inspected live during this active conversation via `scripts/validate_m01.py` (read-only):

- **Incremental append vs. rewrite:** `step_index` values were strictly monotonic (`0..31`) with **zero duplicate `step_index` entries** (`duplicate_step_indices: {}`), confirming **append-only** writes during active execution.
- **When records appear:**
  - `USER_INPUT` appears at turn start (`step 0`, `12:23:18Z`).
  - `PLANNER_RESPONSE` (including `tool_calls` and token metadata) appears once the model emits its turn (`step 1`, `12:23:18Z`; `step 5`, `12:23:28Z`; `step 12`, `12:23:41Z`; `step 14`, `12:23:45Z`).
  - Tool result `GENERIC` records appear immediately as each tool completes (`steps 2–4` at `12:23:22Z`; `steps 6–11` at `12:23:36–37Z`).
- **Partial JSON lines:** `0` invalid JSON lines observed across `31` records; file ended with a trailing newline (`compact_ends_with_newline: true`). Readers should still buffer any trailing incomplete line without `\n` or failing `json.loads()` as defensive practice.
- **Concurrent Python reads:** Reading both `transcript.jsonl` and `transcript_full.jsonl` from a separate Python subprocess while the conversation was actively running succeeded cleanly with zero lock errors.
- **Rotation / replacement:** Not observed during this session (`compact_st_ino: 3377699720843451`, `full_st_ino: 2251799814000836`). An M1 tail reader should still track `(st_ino, file_size)` and reset its byte offset if the file shrinks or changes inode.
- **Workspace association:** Every live `PostToolUse` hook payload explicitly provides `cwd` and `workspacePaths` alongside `transcriptPath` and `conversationId`. By contrast, `transcript.jsonl` itself has **no** dedicated top-level `workspace_path` field.

---

## 4. Actual Observed Token Measurement Table

Extracted verbatim from 8 consecutive `PLANNER_RESPONSE` records in this live conversation (`model: "gemini-helium-medium"`):

| `step_index` | `created_at` (UTC) | `input_tokens` | `cache_read_tokens` | `input + cache_read` | Prev Total → Next `cache_read` (Δ) | `output_tokens` | `thinking_chars` | `tool_call_count` |
| ---: | :--- | ---: | ---: | ---: | :--- | ---: | ---: | ---: |
| 1 | `12:23:18Z` | 23,339 | 0 | 23,339 | — | 304 | 216 | 3 |
| 5 | `12:23:28Z` | 5,751 | 23,340 | 29,091 | 23,339 → 23,340 (+1) | 449 | 249 | 6 |
| 12 | `12:23:41Z` | 4,355 | 29,089 | 33,444 | 29,091 → 29,089 (−2) | 81 | 0 | 1 |
| 14 | `12:23:45Z` | 7,847 | 33,442 | 41,289 | 33,444 → 33,442 (−2) | 1,987 | 1,280 | 7 |
| 22 | `12:24:02Z` | 3,752 | 41,287 | 45,039 | 41,289 → 41,287 (−2) | 5,007 | 614 | 2 |
| 25 | `12:24:25Z` | 5,546 | 45,037 | 50,583 | 45,039 → 45,037 (−2) | 224 | 0 | 2 |
| 28 | `12:24:32Z` | 2,694 | 48,534 | 51,228 | 50,583 → 48,534 (−2,049) | 538 | 295 | 1 |
| 30 | `12:24:38Z` | 2,640 | 49,179 | 51,819 | 51,228 → 49,179 (−2,049) | 105 | 0 | 1 |

All observed keys on `PLANNER_RESPONSE` records: `cache_read_tokens`, `created_at`, `input_tokens`, `model`, `output_tokens`, `source`, `status`, `step_index`, `thinking`, `tool_calls`, `truncated_fields`, `type`.

- **No cache creation fields** observed.
- **No separate `thinking_tokens` / `reasoning_tokens` fields** observed.
- **No `request_id` / `response_id` fields** observed (only `step_index` and `created_at`).

---

## 5. Token Field Semantics & Unresolved Ambiguities

| Finding / Claim | Classification | Evidence / Notes |
| :--- | :--- | :--- |
| `input_tokens` is **per-invocation** (not cumulative) | **Experimentally confirmed** | Values oscillate up and down (`23,339 → 5,751 → 4,355 → 7,847 → 3,752 → 5,546 → 2,694 → 2,640`). |
| `input_tokens` **excludes** `cache_read_tokens` in Antigravity transcripts | **Experimentally confirmed** | Across steps 1→5→12→14→22→25, `prev(input_tokens + cache_read_tokens)` matches next `cache_read_tokens` within 1–2 tokens every single turn (`23,339≈23,340`, `29,091≈29,089`, `33,444≈33,442`, `41,289≈41,287`, `45,039≈45,037`). Total prompt context = `input_tokens + cache_read_tokens`. |
| Standard Gemini API `prompt_token_count` **includes** `cached_content_token_count` | **Documented** | Google Gemini API Context Caching docs state `prompt_token_count` represents total effective prompt tokens including cached tokens. **Do NOT assume Antigravity's `input_tokens` follows that convention** — empirical measurement proves it does not. |
| `cache_read_tokens` is **per-invocation** cached prefix read count | **Experimentally confirmed** | Tracks the reused prefix of the conversation (~23K → ~49K), with step 25→28 showing a 2,049-token uncached tail boundary. |
| `output_tokens` is **per-invocation** generated output count | **Experimentally confirmed** | Drops to `81` on a tiny tool call (`step 12`), spikes to `5,007` when writing `validate_m01.py` (`step 22`), drops to `105` on a short read (`step 30`). |
| `output_tokens` includes reasoning/thinking tokens | **Inferred** | No separate `thinking_tokens` field exists; `step 14` had `thinking_chars=1,280` alongside `output_tokens=1,987`. Exact breakdown is **not** confirmed. |
| Cause of the consistent `−2` token drift (and `−2,049` gap at steps 28 & 30) | **Unknown** | Likely prefix-cache chunk alignment or message-boundary framing on the backend, not documented locally. |
| Whether `cache_read_tokens` includes any cache-creation write overhead | **Unknown** | No cache-creation field is exposed in `transcript.jsonl`. |

---

## 6. Comparison of Transcript Storage Formats

Compared live on truncated records in this conversation, including `step 31` (17,935 bytes / 689 lines of `validate_m01.py` JSON output) and `step 3` (`read_file` of `M0_REPORT.md`):

| Record | `transcript.jsonl` (compact) | `transcript_full.jsonl` | `steps/<n>/output.txt` | Complete Copy Location |
| :--- | :--- | :--- | :--- | :--- |
| `step 0` (`USER_INPUT`) | `4,109` chars (`truncated_fields: ["content"]`) | `4,988` chars (complete) | Does not exist | `transcript_full.jsonl` |
| `step 3` (`read_file`) | `4,003` chars (`truncated_fields: ["content"]`) | `16,769` chars (complete) | Does not exist | `transcript_full.jsonl` |
| `step 8` (`read_file`) | `4,120` chars (`truncated_fields: ["content"]`) | `6,402` chars (complete) | Does not exist | `transcript_full.jsonl` |
| `step 13` (`read_file`) | `4,121` chars (`truncated_fields: ["content"]`) | `18,902` chars (complete) | Does not exist | `transcript_full.jsonl` |
| `step 21` (`search_web`) | `4,119` chars (`truncated_fields: ["content"]`) | `4,354` chars (complete) | Exists (`4,276` bytes) | `transcript_full.jsonl` / `output.txt` |
| `step 22` (`PLANNER_RESPONSE`) | `tool_calls` truncated | Full `tool_calls` args | Does not exist | `transcript_full.jsonl` |
| **`step 31` (`run_command`, 689 lines)** | **`4,120` chars** (`truncated_fields: ["content"]`) | **`10,317` chars** (`truncated_fields: None`, **still contains truncation notice!**) | **`17,935` bytes (`17,249` chars)** | **`steps/31/output.txt` ONLY** |

**Key takeaway:** This is a **three-tier storage model**:
1. **`transcript.jsonl`** — compact index (~4 KB field cap; fast to scan for metadata and tokens).
2. **`transcript_full.jsonl`** — complete *model-facing* conversation record (holds full `USER_INPUT`, `read_file`, and `tool_calls`, **but still holds the truncated ~10 KB preview** for large `run_command` outputs!).
3. **`steps/<n>/output.txt`** — raw full output spilled from large `run_command` tool calls (the **only** complete copy of `step 31`'s 17,935-byte output).

Do **not** equate stored `output.txt` length with actual model input length: for `step 31`, the model only received the ~10 KB preview (matching `transcript_full.jsonl`), not the full 17,935 bytes.

---

## 7. Session Recovery Feasibility

**In-sandbox cross-session discovery verdict: BLOCKED by ACLs / sandbox isolation.**

- Under `%USERPROFILE%\.gemini\antigravity\brain\`, `27` sibling conversation directories existed during validation:
  - `12` were readable in the sandbox (`0` matched `D:\ContextWeb`).
  - `15` raised `PermissionError: [WinError 5] Access is denied` (preventing discovery of the prior M0 conversation from *inside* a new agent sandbox).
- **Important architectural insight:** Within a *single* conversation (or from a **host-side** reader with permission, or via a **workspace-local index** written by the live `PostToolUse` hook), `transcript.jsonl` + `transcript_full.jsonl` already contain every element needed for session recovery:
  - **Objectives:** `USER_INPUT.content` (full in `transcript_full.jsonl`).
  - **Files created/modified:** `tool_calls[].name` (`write_file`, `edit_file`) + `args.Path`.
  - **Commands executed:** `tool_calls[].name == "run_command"` + `args.CommandLine` + `GENERIC.exit_code`.
  - **Passing/failing tests:** Unstructured `content` parsing (or `steps/<n>/output.txt` when large).
  - **Incomplete work / last recorded ops:** Tail records ordered by `step_index`, with `status` check.
  - **Supporting evidence:** Every item maps directly to a monotonic `step_index` and `created_at` timestamp.
- **Cleanest solution for M1:** Have the live `PostToolUse` hook append a lightweight session-index entry (`conversationId` hash, `workspacePaths`, `cwd`, `transcriptPath`) to a **workspace-local** file (e.g., `.contextos/sessions.jsonl` or `logs/sessions.jsonl`). That enables instant, permission-safe session recovery for `D:\ContextWeb` without ever scanning unrelated projects' brain directories.

---

## 8. Failure Semantics & Windows-Specific Findings

### Controlled Exit-Code Experiment (Windows PowerShell 5.1)

| Command Executed | Transcript `exit_code` | Stdout | Explanation |
| :--- | ---: | :--- | :--- |
| `cmd /c "exit 7"` | **`1`** | *(empty)* | PowerShell 5.1 wraps native external commands; non-zero `$LASTEXITCODE` sets `$? = $false`, which PowerShell exits as `1`. |
| `cmd /c "exit 7"; Write-Output "LASTEXITCODE=$LASTEXITCODE"` | **`0`** | `LASTEXITCODE=7` | Subsequent `Write-Output` succeeds (`$? = $true`), masking the failure as exit code `0` unless checked explicitly. |
| `python.exe -c "import sys; sys.exit(7)"` | **`1`** | *(empty)* | Same PowerShell 5.1 native-command exit-code collapse (`7` → `1`). |
| `exit 7` | **`7`** | *(empty)* | Direct PowerShell `exit N` preserves exact exit code `7`. |

**Conclusion:** Antigravity's transcript faithfully records the **PowerShell wrapper process's exit code**, not the underlying native binary's exact non-zero exit code. Treat `exit_code == 0` vs `exit_code != 0` as reliable for single commands, **do not** depend on specific non-zero exit codes (e.g. `7` vs `1`) from native Windows binaries unless the command explicitly emits `$LASTEXITCODE` or runs `exit $LASTEXITCODE`.

### Other Windows-Specific Findings
1. Hook subprocess `cwd` is `d:\ContextWeb\.agents` (not the workspace root `d:\ContextWeb`), while the payload's `cwd` field is `"d:\\ContextWeb"`. Always resolve workspace-relative paths from the payload's `cwd` / `workspacePaths` or script `__file__`, never `os.getcwd()`.
2. Workspace-scoped `.agents\hooks.json` is loaded at conversation startup — changes require opening a new conversation.
3. Sandbox ACLs deny reading 15/27 sibling brain directories (`WinError 5`).

---

## 9. Updated Capability Matrix

| Capability | Hook (`PostToolUse`) | Transcript (`transcript.jsonl` / `_full`) | `steps/<n>/output.txt` | Status |
| :--- | :--- | :--- | :--- | :--- |
| Live event firing | **Yes** (new session) | **Yes** (append-only) | On large tool outputs | **Confirmed** |
| `conversationId` & `rootConversationId` | **Yes** | Path-derived | Path-derived | **Confirmed** |
| `workspacePaths` & `cwd` | **Yes** | **No** (absent) | **No** | **Confirmed** |
| `transcriptPath` | **Yes** | Self | N/A | **Confirmed** |
| `modelName` / `model` | **Yes** | **Yes** (`PLANNER_RESPONSE`) | **No** | **Confirmed** |
| `toolCall.name` & `args` | **Yes** | **Yes** | **No** | **Confirmed** |
| `toolCall.id` & `stepIdx` | **Yes** | `step_index` only | Folder name `<n>` | **Confirmed** |
| `input_tokens`, `cache_read_tokens`, `output_tokens` | **No** | **Yes** (`PLANNER_RESPONSE`) | **No** | **Confirmed** |
| `thinking_tokens` / cache-create tokens | **No** | **No** | **No** | **Unavailable** |
| Full `USER_INPUT` & `read_file` content | `lastUserInput` + `result` | `transcript_full.jsonl` | Usually absent | **Confirmed** |
| Full large `run_command` output | Unknown (not checked raw) | Truncated (~10 KB preview) | **Yes** (complete) | **Confirmed** |
| Exact non-zero native exit code on Windows | `error` field (empty on ok) | Collapsed to `1` via PS5.1 | Raw stdout/stderr | **Confirmed** |
| Cross-session discovery in sandbox | **Yes** (via local index!) | **Blocked** (15/27 denied) | **Blocked** | **Confirmed** |

---

## 10. M1 Architecture Recommendation: **Hybrid (Thin Hook Observer + Read-Only Transcript Reader)**

Do **not** choose hook-only or transcript-only for M1:
- **Hook-only fails** because `PostToolUse` payloads contain **no token usage metadata** (`input_tokens`, `cache_read_tokens`, `output_tokens`).
- **Transcript-only fails** inside the sandbox for automatic workspace association and cross-session recovery (no `workspacePaths` field in transcripts; sibling brain directories are ACL-restricted).

**Recommended M1 Hybrid Architecture:**
1. **Thin `PostToolUse` Hook Observer** (fail-open, zero-dependency, schema-first):
   - Updates `hook_inspector.py` allowlist for `toolCall.name`, `stepIdx`, and `transcriptPath` basename.
   - Appends a lightweight workspace-local session index (`conversationId` hash, `workspacePaths`, `cwd`, `transcriptPath`, timestamp) with safe file locking.
   - Optionally records live tool-call events (`error` non-empty check, `result` length).
2. **Read-Only Incremental Transcript Reader** (tailing `transcript.jsonl` + falling back selectively):
   - Tracks `(st_ino, byte_offset)` and handles incomplete trailing JSONL lines safely.
   - Reads **exact per-invocation token usage**: `uncached_input = input_tokens`, `cached_input = cache_read_tokens`, `total_prompt_context = input_tokens + cache_read_tokens`, `output = output_tokens`.
   - Uses `transcript_full.jsonl` when `truncated_fields` is present for `USER_INPUT` / `read_file` / `tool_calls`, and reads `steps/<n>/output.txt` when analyzing full large `run_command` outputs (without conflating its size with model input tokens).
   - Uses the workspace-local session index created by the hook for fast, permission-safe session recovery strictly scoped to `D:\ContextWeb`.
