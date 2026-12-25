# ContextOS — M0 Technical Feasibility Report

> **Date:** 2026-12-25  
> **Environment:** Windows (`win32`), Python `3.12.4`, Workspace `D:\ContextWeb`  
> **Scope:** M0 Technical Feasibility Investigation ONLY. No database, compression, MCP server, dashboard, or paid APIs were implemented.

---

## 1. Project Files Created

```text
D:\ContextWeb\
├── .gitignore                        # Excludes logs/, *.jsonl, __pycache__/, .env
├── .agents\hooks.json                # Workspace-scoped PostToolUse hook config
├── hooks.example.json                # Clean template configuration
├── inspector\
│   ├── __init__.py
│   └── hook_inspector.py             # Zero-dependency, read-only, fail-open inspector
├── scripts\
│   ├── test_inspector_stdin.py       # Offline synthetic stdin test harness
│   └── inspect_transcript.py         # Read-only transcript JSONL schema inspector
├── test_workspace\
│   ├── sample.txt                    # Used for read/re-read/edit controlled tests
│   └── test_math.py                  # Used for passing/failing unittest tests
├── logs\                             # Ignored by Git; stores sanitized metadata only
│   └── hook_events.jsonl
└── docs\
    └── M0_REPORT.md                  # This report
```

**Pre-existing configuration check:**
- `D:\ContextWeb` was completely empty before M0.
- Neither `%USERPROFILE%\.gemini\config\hooks.json` nor `%USERPROFILE%\.gemini\antigravity\hooks.json` existed, so no existing hooks were modified or overwritten.

---

## 2. Installation, Disable, and Removal Instructions

### Enable (already configured for this workspace)
`.agents\hooks.json` registers a workspace-level `PostToolUse` hook pointing to absolute paths:
```json
{
  "contextos-m0-inspector": {
    "enabled": true,
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "C:/Users/Aarsh/AppData/Local/Programs/Python/Python312/python.exe D:/ContextWeb/inspector/hook_inspector.py",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```
> **Note:** Open a **new conversation** inside `D:\ContextWeb` (or reload the workspace) to confirm whether Antigravity loads `.agents\hooks.json` at session startup.

### Disable temporarily (without deleting files)
Change `"enabled": true` to `"enabled": false` in `D:\ContextWeb\.agents\hooks.json`.

### Remove completely
```powershell
Remove-Item -Recurse -Force D:\ContextWeb\.agents
Remove-Item -Recurse -Force D:\ContextWeb\logs
```
If you want to remove the entire M0 project later, delete `D:\ContextWeb`. Nothing global in `%USERPROFILE%\.gemini\config\` was changed.

---

## 3. Sanitized Example Event Payloads (Offline Synthetic Verification)

All 4 synthetic cases in `scripts\test_inspector_stdin.py` passed with `exit=0`, `stdout='{}'`, `stderr=''`:

```json
{"captured_at_utc": "2026-12-25T12:00:50.464434+00:00", "inspector_version": "m0-0.1.0", "stdin_len_bytes": 186, "process_cwd": "D:\\ContextWeb", "platform": "win32", "parse_status": "ok", "top_level_keys": ["conversationId", "output", "toolCall"], "schema": {"type": "dict", "len": 3, "keys": {"conversationId": {"type": "str", "len_chars": 36, "len_lines": 1, "id_hash": "7ac1b8d7010b"}, "toolCall": {"type": "dict", "len": 2, "keys": {"toolName": {"type": "str", "len_chars": 11, "len_lines": 1, "value": "run_command"}, "args": {"type": "dict", "len": 1, "keys": {"CommandLine": {"type": "str", "len_chars": 18, "len_lines": 1}}}}}, "output": {"type": "str", "len_chars": 24, "len_lines": 3}}}}
{"captured_at_utc": "2026-12-25T12:00:50.637597+00:00", "inspector_version": "m0-0.1.0", "stdin_len_bytes": 130, "process_cwd": "D:\\ContextWeb", "platform": "win32", "parse_status": "ok", "top_level_keys": ["output", "toolCall"], "schema": {"type": "dict", "len": 2, "keys": {"toolCall": {"type": "dict", "len": 2, "keys": {"toolName": {"type": "str", "len_chars": 11, "len_lines": 1, "value": "run_command"}, "args": {"type": "dict", "len": 1, "keys": {"CommandLine": {"type": "str", "len_chars": 9, "len_lines": 1}}}}}, "output": {"type": "str", "len_chars": 37, "len_lines": 1, "redacted": true}}}}
{"captured_at_utc": "2026-12-25T12:00:50.786999+00:00", "inspector_version": "m0-0.1.0", "stdin_len_bytes": 15, "process_cwd": "D:\\ContextWeb", "platform": "win32", "parse_status": "invalid_json", "error_type": "JSONDecodeError"}
{"captured_at_utc": "2026-12-25T12:00:50.950682+00:00", "inspector_version": "m0-0.1.0", "stdin_len_bytes": 0, "process_cwd": "D:\\ContextWeb", "platform": "win32", "parse_status": "empty_stdin"}
```

Notice:
- `conversationId` was hashed (`id_hash`) rather than stored raw.
- `API_KEY=sk-...` triggered `"redacted": true` with no value written to disk.
- Raw `CommandLine` and raw `output` strings were never persisted—only lengths and types.
- Invalid JSON and empty stdin both failed open cleanly (`exit=0`, `{}`).

---

## 4. Observed Antigravity Transcript Structure (Verified Live)

Inspected file:
`C:\Users\Aarsh\.gemini\antigravity\brain\<conversation-id>\.system_generated\logs\transcript.jsonl`
(companion file `transcript_full.jsonl` also exists in the same folder: `198,861` bytes vs. `101,102` bytes for compact `transcript.jsonl` at the time of inspection).

**Compact `transcript.jsonl` metrics (53 lines inspected, 0 invalid JSON lines):**
- **Record types (`type`):** `GENERIC` (39), `PLANNER_RESPONSE` (11), `USER_INPUT` (3).
- **Sources (`source`):** `MODEL` (50), `USER_EXPLICIT` (3).
- **Statuses (`status`):** `DONE` (57 on follow-up check).
- **Models (`model`):** `gemini-helium-medium` (12 on follow-up check).
- **Exit codes (`exit_code`):** `{0: 8, 1: 2}` across tool command executions.
- **Truncated records:** 13 records contained `truncated_fields` (indicating `transcript_full.jsonl` holds the untruncated version).

**Observed top-level keys and types:**

| Key | JSON Type | Present On | Notes |
| :--- | :--- | :--- | :--- |
| `step_index` | `int` | Every record | Monotonic step ordering |
| `source` | `str` | Every record | `MODEL`, `USER_EXPLICIT` |
| `type` | `str` | Every record | `USER_INPUT`, `PLANNER_RESPONSE`, `GENERIC` |
| `status` | `str` | Every record | Observed `DONE` |
| `created_at` | `str` | Every record | ISO timestamp |
| `content` | `str` | Most records | User text, assistant text, or tool output |
| `truncated_fields` | `list` | Large records | Signals truncation in compact log |
| `model` | `str` | `PLANNER_RESPONSE` | e.g. `gemini-helium-medium` |
| `input_tokens` | `int` | `PLANNER_RESPONSE` | **Exact provider-reported input tokens** |
| `cache_read_tokens` | `int` | `PLANNER_RESPONSE` | **Exact prompt-cache read tokens** |
| `output_tokens` | `int` | `PLANNER_RESPONSE` | **Exact output tokens** |
| `tool_calls` | `list` | Planner tool turns | Contains `name` and `args` dict (`CommandLine`, `Path`, `Content`, `Target`, `Replacement`, etc.) |
| `exit_code` | `int` | Command results | Observed `0` and `1` |
| `thinking` | `str` | Some planner turns | Present on 5 of 53 inspected records |

> **Major M0 Discovery:** Earlier planning assumed Antigravity did *not* expose provider-reported token usage locally. Empirical inspection of `transcript.jsonl` proves it **does** expose `input_tokens`, `cache_read_tokens`, and `output_tokens` on every `PLANNER_RESPONSE` record.

---

## 5. Controlled Testing Results & Windows Compatibility Findings

| Controlled Test | Observed Result |
| :--- | :--- |
| Read `test_workspace\sample.txt` (1st & 2nd time) | Both succeeded cleanly; identical contents returned (`Showing lines 1-2 of 2`). |
| Modify `test_workspace\sample.txt` | `edit_file` succeeded (`+1/-0` lines). |
| Successful command (`Write-Output 'M0_SUCCESS_CMD_OK'`) | `exit_code=0`, stdout captured cleanly. |
| Deliberately failing command (`cmd /c "exit 7"`) | **Windows finding:** PowerShell wrapper reported `exit_code=1` instead of `7`. |
| Passing unit test (`unittest -k test_add_pass`) | `exit_code=0`, `Ran 1 test in 0.000s OK`. |
| Failing unit test (`unittest -k test_add_intentional_fail`) | `exit_code=1`, full traceback & `AssertionError: 4 != 5` captured. |
| Large synthetic output (250 lines) | Tool output truncated inline (~6.9 KB previewed out of 16,795 bytes) and full output written to `steps/53/output.txt`. |
| Live `PostToolUse` hook trigger in same session | **Did NOT fire during the same already-running conversation** (`logs\hook_events.jsonl` still contained only the 4 offline synthetic rows). |
| New conversation continuity test | **Requires user action:** Open a fresh conversation in `D:\ContextWeb` and run one harmless command (e.g. `Write-Output hi`) to test whether Antigravity loads `.agents\hooks.json` at startup. |

**Key Windows compatibility takeaways:**
1. Always store absolute paths with forward slashes (or properly escaped JSON backslashes) in `hooks.json`.
2. Do not rely on exact non-zero exit codes (e.g., `7` vs `1`) passing through PowerShell command wrappers without verifying `$LASTEXITCODE`.
3. Large tool outputs are already auto-spilled by Antigravity to `steps/<n>/output.txt` — a future ContextOS observer can reference those files instead of duplicating giant blobs.

---

## 6. Capability Matrix

### A. Live `PostToolUse` Hook Payload
*(Status reflects official documentation + M0 offline test; live firing must be confirmed in a **new** conversation.)*

| Field | Status | Notes |
| :--- | :--- | :--- |
| Conversation ID | **Requires further testing** | Documented as `conversationId`, not yet observed live |
| Transcript path | **Requires further testing** | Needs live new-conversation payload capture |
| Workspace paths | **Requires further testing** | Needs live new-conversation payload capture |
| Model name | **Requires further testing** | Likely unavailable in hook (available in transcript) |
| Tool name | **Requires further testing** | Documented as `toolCall.toolName` |
| Tool arguments | **Requires further testing** | Documented as `toolCall.args` |
| Tool output | **Requires further testing** | Documented as `output` |
| Execution status | **Requires further testing** | Needs live capture |
| Exit code | **Requires further testing** | Needs live capture |
| Error information | **Requires further testing** | Needs live capture |
| Timestamps | **Unavailable (native) / Added locally** | Inspector adds `captured_at_utc` |
| Token usage metadata | **Unavailable (per official docs)** | Not supplied in hook payloads |

### B. On-Disk Transcript (`transcript.jsonl` / `transcript_full.jsonl`)
*(Verified directly on this Windows machine.)*

| Field | Status | Evidence |
| :--- | :--- | :--- |
| User messages | **Available** | `type == "USER_INPUT"`, `source == "USER_EXPLICIT"`, `content` |
| Assistant responses | **Available** | `type == "PLANNER_RESPONSE"`, `content` |
| Tool calls & args | **Available** | `tool_calls[].name`, `tool_calls[].args` |
| Tool results | **Available** | `GENERIC` records `content` (full text in `transcript_full.jsonl` when truncated) |
| File changes | **Partially available** | Recorded inside `edit_file`/`write_file` `tool_calls.args`, not as structured unified git diffs |
| Command history | **Available** | `tool_calls[].args.CommandLine` + `exit_code` |
| Test results | **Available** | Present in command `content` (unstructured text) |
| Errors | **Partially available** | `exit_code` + stderr/tracebacks inside `content`; no separate structured `error` object |
| Interrupted operations | **Requires further testing** | Need to observe a mid-stream cancelled/errored turn (all 57 observed records had `status == "DONE"`) |
| Token usage | **Available (MAJOR WIN)** | `input_tokens`, `cache_read_tokens`, `output_tokens` on every `PLANNER_RESPONSE` |
| Model name | **Available** | `model` string on every `PLANNER_RESPONSE` |
| Timestamps | **Available** | `created_at` ISO string on every record |

---

## 7. Feasibility Assessment

| Capability | Feasibility Verdict | Recommended Strategy for M1+ |
| :--- | :--- | :--- |
| **Token Tracking** | **HIGH (Better than expected!)** | Read **exact provider-reported** `input_tokens`, `cache_read_tokens`, and `output_tokens` directly from `transcript.jsonl` (incremental tail reader). Use local `tiktoken` *only* to break down per-tool-call byte/token shares! |
| **Session Recovery** | **HIGH** | `transcript.jsonl` + `transcript_full.jsonl` already contain every user prompt, tool call, command, exit code, and assistant response in clean JSONL. Build an offline parser that extracts Universal State JSON directly from transcripts. |
| **Future Output Optimization** | **MEDIUM (Pending live hook confirmation)** | Antigravity already truncates very large tool outputs and spills them to `steps/<n>/output.txt`. Before building live rewriting, confirm `.agents\hooks.json` fires in a **new** conversation and measure whether rewriting actually reduces `input_tokens` across turns (using the newly discovered transcript token fields!). |

---

## 8. Limitations & Unexpected Behavior

1. **Workspace hook didn't fire mid-session:** `.agents\hooks.json` was created inside an already-active conversation and produced zero live events. Needs a fresh conversation test.
2. **Exit code normalization on Windows:** `cmd /c "exit 7"` surfaced as `exit_code=1` in the PowerShell tool runner.
3. **Transcript truncation:** Compact `transcript.jsonl` truncates 13/53 records (`truncated_fields`); parsers that need full outputs must fall back to `transcript_full.jsonl`.
4. **Private path:** Transcripts live under `%USERPROFILE%\.gemini\antigravity\brain\<conversation-id>\.system_generated\logs\`, which is an internal Antigravity layout and could change in future Antigravity updates (always treat as optional/versioned adapter).

---

## 9. Learning Notes — Major Implementation Decisions

### 1. Zero-dependency Python standard library
- **What:** `hook_inspector.py` and `inspect_transcript.py` import only stdlib (`json`, `hashlib`, `pathlib`, `re`, `datetime`, `collections`).
- **Why:** Runs instantly on any Python 3.12 install with zero setup and no virtualenv breakage inside hooks.
- **How:** Reads `sys.stdin`, recursively walks JSON objects to record schema metadata, writes one JSON line to `logs\hook_events.jsonl`.
- **Why chosen:** Fastest startup time and easiest to read end-to-end.
- **Alternatives:** Pydantic, Typer, or Node/TS script (heavier startup for a per-tool-call hook).
- **Manual verification:** `python D:\ContextWeb\scripts\test_inspector_stdin.py`.

### 2. Fail-open contract (`try/except Exception` → `{}` + exit `0`)
- **What:** Any crash, bad JSON, or disk error is swallowed and returns `{}` with exit code `0`.
- **Why:** A diagnostic observer must never break your coding agent.
- **How:** Wraps `read → inspect → write` in a single top-level handler and flushes `{}\n`.
- **Alternatives:** Raising errors or returning non-zero exit codes (could interrupt or stall tool loops).
- **Manual verification:** Pass invalid JSON via `echo "{bad" | python inspector\hook_inspector.py`.

### 3. Schema-only logging + allowlist + secret regex
- **What:** Only field names, JSON types, string lengths, line counts, SHA-256 ID prefixes, and safe scalars (`toolName`, `status`, `exitCode`, etc.) are written.
- **Why:** Prevents accidentally capturing API keys, `.env` files, or private code inside diagnostic logs.
- **How:** Recursive `summarize_schema()` checks `_is_sensitive_key()` and `SECRET_PATTERN` before recording anything.
- **Alternatives:** Dumping raw `stdin` JSON (unsafe for real projects).
- **Manual verification:** Open `logs\hook_events.jsonl` after running `test_inspector_stdin.py` and confirm `"redacted": true` appears with no `sk-...` string.

### 4. Workspace-local `.agents\hooks.json` instead of global `~/.gemini/config/hooks.json`
- **What:** Scoped the hook strictly to `D:\ContextWeb`.
- **Why:** Keeps all your other Antigravity projects completely unaffected during M0 testing.
- **Alternatives:** Global `~/.gemini/config/hooks.json` (harder to isolate, impacts every session).
- **Manual verification:** Delete `.agents\` to uninstall cleanly with zero global side effects.

---

## Recommended Next Step (Before Starting M1)

1. Open a **new conversation** in `D:\ContextWeb` and run a single harmless tool call (e.g., `Write-Output "HOOK_TEST"`).
2. Check whether `D:\ContextWeb\logs\hook_events.jsonl` gained new entries beyond the 4 offline synthetic lines.
3. Share the sanitized result — then we can lock down M1 knowing **both** exact live `PostToolUse` hook fields and our already-verified `transcript.jsonl` token/recovery source.
