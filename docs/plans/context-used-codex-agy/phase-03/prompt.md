# Phase 3: Codex reads context from its rollout file after exit

## Goal & Outcome
- Plan Goal: `Usage.context_used` for Codex and Agy has the same meaning as for Claude, the tokens of the latest model request plus its output, in `UsageUpdated` events and in `Result.usage`.
- Phase Outcome: Codex `Result.usage` and the final `UsageUpdated` carry `context_used` and `context_window` from the last `token_count` event of the session's rollout file, read once after the process exits.

## Context & Architecture
- Code root: `/home/ngosi/projects/coding-agent-cli` | Records root: `/home/ngosi/projects/coding-agent-cli` | Branch: `main` | Base: `refs/plans/context-used-codex-agy/phase-03/base`
- Prior State: Phase 1 made Agy report `context_used`. Phase 2 added `CliDriver._post_exit_read_back(self, req, session_id) -> Mapping[Path, bytes]` to `src/coding_agent_cli/driver.py`. `CliDriver.run` calls it after the process exits and before `parser.finish(read_back)`, but not after a spawn failure. It passes the last `SessionIdentified.session_id`, or `req.session_id` when there is none. It copies the result into a `dict` and merges it into `read_back`. A hook exception becomes a parser error, and `finish` still runs. After `finish`, the base sends one final `UsageUpdated(usage=facts.usage)` when `facts.usage != Usage()` and differs from the last sent usage. Full suite: 453 passed, 1 skipped, 4 deselected.
- Code Context:
  - `src/coding_agent_cli/_drivers/codex.py`: imports `os`, `Iterable`, `Mapping`, `Path`, `Any`, `ClassVar`, `Literal`, `CliDriver`, `Facts`, `Launch`, `Parser`, `RequestError`, the events, `Diagnostic`, `ErrorCode`, `Request`, `Usage`, and `as_int` from `._common`. `as_int` returns `int | None`, rejects `bool`, and accepts negative integers and integer strings.
  - `_CodexParser.__init__(self)` takes no arguments today. It holds `_session_id` (set from `thread.started.thread_id`), `_usage` (set by `_handle_usage` from `turn.completed.usage` with `input_tokens`, `output_tokens`, `cached_input_tokens`, `cache_write_input_tokens`; turn totals, never context). `finish(self, read_back)` returns `Facts(session_id=self._session_id, model=None, usage=self._usage, num_turns=None, error=self._error, error_text=...)`.
  - `CodexDriver.launch` builds `codex exec --json [options] [resume <session_id>] -`. `CodexDriver.parser(self, req)` returns `_CodexParser()`.
  - The only UUID pattern in the package is `_UUID_PATTERN` in `src/coding_agent_cli/_drivers/agy.py`, private to that module. Define a new one in `codex.py`.
  - Rollout file format, evidence from codex-cli 0.173.0: path `$CODEX_HOME/sessions/YYYY/MM/DD/rollout-<timestamp>-<thread_id>.jsonl`. Line 1 is `{"type": "session_meta", "payload": {"id": "<thread_id>", ...}}`. Token events are `{"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 19288, "cached_input_tokens": 7040, "cache_write_input_tokens": 0, "output_tokens": 80, "reasoning_output_tokens": 0, "total_tokens": 19368}, "total_token_usage": {...same keys...}, "model_context_window": 258400}}}`. `info` can be `null` in some `token_count` events.
  - `tests/test_codex_driver.py`: `_req(tmp_path, **overrides)` builds a `Request`. `test_codex_driver_run_end_to_end` writes a fake codex Python script and uses `tests.launchers.install_launcher(tmp_path, "codex", script)` to get an executable, then runs `CodexDriver().run(_req(tmp_path, executable=str(launcher)), on_event=seen.append)`. Its `thread_id` is `"sess-e2e"`, which is not a UUID.
- Interfaces:
  - Uses: `src/coding_agent_cli/driver.py`: `CliDriver._post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]` from Phase 2.

## Design to implement
`CodexDriver._post_exit_read_back(self, req, session_id)`:
1. Return `{}` if `session_id` is `None` or is not a UUID. Do this before any file system access.
2. Codex home: `req.env["CODEX_HOME"]`, then `os.environ["CODEX_HOME"]`, then `Path.home() / ".codex"`. An empty value counts as not set.
3. Return `{}` if `<home>/sessions` is a symlink or is not a folder.
4. Search folders `YYYY`, then `MM`, then `DD` with numeric names only, newest first, and never follow symlinks. In each day folder, find a regular file, not a symlink, whose name starts with `rollout-` and ends with `-<session_id>.jsonl`. Stop after 10,000 folder entries in total. Use module constants for the limits.
5. Open the file with `O_RDONLY | O_NOFOLLOW | O_CLOEXEC`, using `getattr(os, ..., 0)` for flags that the platform lacks. Return `{}` if `os.fstat` does not show a regular file.
6. If the file has 2 MiB or less, read all of it. Otherwise read the first line, at most 64 KiB, and the last 2 MiB. Drop the first partial line of the tail. Join the first line and the tail with `\n`.
7. Return `{path: data}`. Return `{}` on any `OSError`. Close the file descriptor on every path.

`_CodexParser`:
1. `__init__(self, *, requested_session: str | None = None)`. `CodexDriver.parser(req)` passes `requested_session=req.session_id`.
2. `finish(read_back)` picks the entry whose file name ends with `-<sid>.jsonl`, where `sid` is `self._session_id` or else `requested_session`. No I/O in the parser.
3. The first line must parse to `{"type": "session_meta", "payload": {"id": sid, ...}}`. Otherwise ignore the bytes.
4. Ignore a last line without `\n`. Ignore lines that are not JSON objects. Decode bytes as UTF-8 with `errors="replace"`.
5. The last line `{"type": "event_msg", "payload": {"type": "token_count", "info": {...}}}` whose `info.last_token_usage` has integer `input_tokens`, `output_tokens`, and `reasoning_output_tokens` sets the value. `used = input + output - reasoning`. Ignore the line if `used < 0`. Never read `total_token_usage` for the context.
6. `context_window = as_int(info["model_context_window"])` when it is above 0, else `None`. It comes from the same line as `used`.
7. `Facts.usage = dataclasses.replace(self._usage, context_used=used, context_window=window)` when a value exists, else `self._usage`.

## Invariants & Boundaries
- Preserve: `_CodexParser` performs no I/O. Launch argv and stream parsing of other events do not change. Existing Codex replay tests pass unchanged.
- No runtime dependency. Never log or put in an exception message a path, an environment value, or file content.
- Tests must not read the real `~/.codex`. Each test that calls the hook or `CodexDriver().run` with a UUID session id sets `CODEX_HOME` in `Request.env` or patches `os.environ` and `Path.home` with `monkeypatch` to a temp folder.
- Out of Scope: `driver.py`, other drivers, fixtures, `tests/replay.py`, `scripts/`, docs, and Phase 4. Do not run the `codex` binary or `pytest -m live`.

## Files
Allowed production and test paths:
- `src/coding_agent_cli/_drivers/codex.py` (modify: hook override, parser constructor, rollout parsing in `finish`)
- `tests/test_codex_driver.py` (modify: parser, hook, and end-to-end tests)

Worker-owned phase records:
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-03/notes.md` (append `## Task <M>` blocks)
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-03/journal.md` (append `# EXTERNAL RESPONSE` under `## Implementation Response`)

Read-only / Forbidden:
- Do not edit `PLAN.md`, `DESIGN.md`, `.handover.md`, `prompt.md`, other phases, dependencies, or secrets.

## Tasks
- task-1: Write failing parser tests in `tests/test_codex_driver.py` that call `finish` with built rollout bytes: the last valid `token_count` wins over an earlier one with larger values; `total_token_usage` that differs from `last_token_usage` is not used; `model_context_window` missing or 0 gives `context_window is None`; a wrong `session_meta` id, a first line that is not `session_meta`, no `token_count`, `info: null`, missing `reasoning_output_tokens`, `used < 0`, and a last line without `\n` each give `context_used is None` and `context_window is None` with the other usage fields unchanged; resume uses `requested_session` when no `thread.started` arrived; an empty `read_back` gives the current behavior.
- task-2: Write failing hook tests with a temp `CODEX_HOME`: precedence of `req.env`, `os.environ`, and `Path.home() / ".codex"`, with an empty value treated as not set; newest-first search finds the file in the newest matching day folder; a symlinked `sessions` folder, a symlinked day folder, and a symlinked rollout file give `{}`; a non-UUID id gives `{}` without touching the file system; a file above 2 MiB returns the first line plus a tail that starts at a line boundary and contains the last `token_count`; an unreadable file gives `{}`. Add one end-to-end `CodexDriver().run` test with a fake codex script that prints a UUID `thread_id` and a `turn.completed`, a temp `CODEX_HOME` that holds the matching rollout file, and assertions that the last `UsageUpdated` before `RunCompleted` equals `Result.usage`, with the expected `context_used` and `context_window`.
- task-3: Implement the design in `codex.py`. Run the tests to GREEN.

## Done When
- For rollout bytes whose last `token_count` has `input_tokens` 19288, `output_tokens` 80, `reasoning_output_tokens` 0, and `model_context_window` 258400, `Facts.usage.context_used == 19368` and `context_window == 258400`.
- Each failure use case gives `context_used is None` and `context_window is None` with the other usage fields unchanged.
- The end-to-end run emits a final `UsageUpdated` equal to `Result.usage`.
- Existing Codex replay tests pass unchanged.
- Run from `/home/ngosi/projects/coding-agent-cli`, once each:
  - `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py`
- For final verification, run only the commands listed above. The Coordinator runs the other phase `Verification Checks`.

## Rules
Read and follow these bundled contracts:
- Contract: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/worker-contract.md`
- Response: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/erp.md`
- Notes: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/notes-template.md`
- Journal: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/journal-template.md`

Role boundary: You are the phase implementer, not Coordinator. Edit code only in `/home/ngosi/projects/coding-agent-cli`. Write phase records only under `/home/ngosi/projects/coding-agent-cli`. Leave Coordinator skills and Refract job submission to the Coordinator.

## Response Format
Append the complete `# EXTERNAL RESPONSE` block to `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-03/journal.md`, then return that block and the matching status line from `erp.md`.
