# Context Size for the Codex and Agy Drivers Design

**Status:** Confirmed 2026-12-11
**Consultation:** adviser job `4874e308-d512-4ae2-a5eb-f3a964c255da` recommended a private post-exit read-back hook on `CliDriver`, a final `UsageUpdated` reconciliation in the base, and a parser without I/O. The Coordinator checked its claims against the code.

## Purpose

GitHub issue #8. `Usage.context_used` and `Usage.context_window` are set only by the Claude and Pi drivers. Codex and Agy leave both `None`. A caller that decides between resuming a session and starting a fresh one needs the current context size. The meaning is the same as the Claude driver: the tokens of the latest model request plus its output.

The change also fixes a related Agy bug. `types.Usage` says "``input`` includes cache reads and writes once". The Agy driver sets `input` without `cache_read_tokens`.

## Users and Success Criteria

Users: library callers that run `codex` or `agy` through `run`, `stream`, or `run_sync`, such as Refract.

Success criteria:

- Agy: `context_used` equals `input_tokens + cache_read_tokens + output_tokens` of the latest DONE step with a non-zero counter. For `agy/1.5.9/shell.stdout.jsonl` the value is 10182.
- Agy: `Usage.input` equals `input_tokens + cache_read_tokens`. For `agy/1.5.9/shell.stdout.jsonl` the final value is 20104.
- Agy: `context_window` stays `None`.
- Codex: `context_used` equals `last_token_usage.input_tokens + output_tokens - reasoning_output_tokens` of the last `token_count` event in the rollout file of the run's session. `context_window` equals `model_context_window` when it is present and positive.
- Codex never uses `total_token_usage` as the context size.
- Both fields stay `None` when no source exists.
- `UsageUpdated` events and `Result.usage` carry the same final values.
- `uv run ruff format`, `uv run ruff check --fix`, `uv run pyright`, and `uv run pytest` pass.

## Constraints, Invariants, and Non-Goals

Constraints and invariants, from `AGENTS.md` and the v2 design:

- No runtime dependency.
- No driver adds a permission, approval, or sandbox-bypass flag.
- No prompt, argv, or environment value is logged.
- Every exit path kills the process tree and deletes temp files.
- Parsers stay synchronous and perform no I/O.
- `CliDriver.run` stays `@final`.
- The public API does not change. `CliDriver`, `Launch`, `Parser`, `Facts`, `__all__`, and the README signatures stay the same.

This design reverses one v2 non-goal: "Codex rollout file reading". The new reader reads one file once after exit. It does not restore the v1 `codex_rollout.py` collector.

Non-goals:

- Polling the rollout during the run.
- Rollout rotation, truncation, or compaction tracking.
- Codex model detection. `Result.model` stays `None` for Codex.
- A public post-exit hook.
- A context window for Agy.
- Changes to the Claude and Pi drivers.
- `CHANGELOG.md`, which release-please owns.

## Chosen Approach

1. The base `CliDriver` gets one private method that runs after exit and returns extra read-back bytes.
2. The Codex driver overrides it to read its rollout file. The Codex parser reads the bytes in `finish`.
3. The base sends one final `UsageUpdated` when `Facts.usage` is different from the last `UsageUpdated`.
4. Agy changes stay in its parser.

Rejected alternatives:

- A public `CliDriver` hook that returns paths: it adds public API for one driver, and the base would read the paths without limits.
- A `Parser` method that returns a folder and a file name ending: it puts the Codex folder layout into the shared base code.
- File reads in the Codex parser in `finish` or on `turn.completed`: they break the no-I/O rule, replay tests would read `~/.codex`, and the file can be incomplete when `turn.completed` arrives.
- A parser method that returns events after exit: it changes the `Parser` protocol.

## Architecture and Data Flow

### Agy parser, `src/coding_agent_cli/_drivers/agy.py`

Evidence: `agy/1.5.9/shell.stdout.jsonl:13` has `input_tokens` 2169, `cache_read_tokens` 7947, `output_tokens` 66, and `total_tokens` 2235. `total_tokens` equals input plus output, so `input_tokens` does not include cache reads. All Agy fixtures show `thinking_tokens` 0, so the formula does not use `thinking_tokens`.

1. `_handle_usage` with `cumulative=False`: add `input_tokens + cache_read_tokens` to the input total. If any of `input_tokens`, `cache_read_tokens`, and `output_tokens` is above 0, set `_context_used = input_tokens + cache_read_tokens + output_tokens`.
2. `_handle_usage` with `cumulative=True`: set the input total to `input_tokens + cache_read_tokens`. Keep `_context_used`.
3. `_build_usage` adds `context_used=self._context_used`. Each `UsageUpdated` and `finish` use `_build_usage`.

### Base, `src/coding_agent_cli/driver.py`

1. Add `def _post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]` to `CliDriver`. The default returns `{}`.
2. In `run()`, `emit` records the `session_id` of the last `SessionIdentified` event and the `usage` of the last `UsageUpdated` event that it sends.
3. After `run_transport` returns, and when `outcome.spawn_failure` is empty, `run()` calls `read_back.update(self._post_exit_read_back(req, seen_session_id or req.session_id))` in its own `try` block before `parser.finish(read_back)`. An exception from the hook sets `parser_error`, as an exception from `finish` does, and `finish` still runs with the bytes already in `read_back`. Ruling 2026-12-11 after review `41df49a7`, approved by the user.
4. After `run()` closes the open messages, it sends `UsageUpdated(usage=facts.usage)` if `facts.usage != Usage()` and `facts.usage != last_usage`, also after a parser error. This event comes before `RunCompleted`. Ruling 2026-12-11 after review `41df49a7`, approved by the user: a parser error no longer suppresses this event, so the last `UsageUpdated` always equals `Result.usage` when usage is known.

The hook runs after the transport cleanup hook, so it does not use the 3.0 second cleanup budget.

### Codex driver, `src/coding_agent_cli/_drivers/codex.py`

`CodexDriver._post_exit_read_back(req, session_id)`:

1. Return `{}` if `session_id` is `None` or is not a UUID.
2. Get the Codex home from `req.env["CODEX_HOME"]`, then `os.environ["CODEX_HOME"]`, then `Path.home() / ".codex"`. An empty value counts as not set.
3. Return `{}` if `<home>/sessions` is a symlink or is not a folder.
4. Search folders `YYYY/MM/DD` with numeric names, newest first, and do not follow symlinks. In each day folder, find a regular file, not a symlink, whose name starts with `rollout-` and ends with `-<session_id>.jsonl`. Stop after 10,000 folder entries.
5. Open the file with `O_RDONLY | O_NOFOLLOW | O_CLOEXEC` where the platform has these flags. Return `{}` if `fstat` does not show a regular file.
6. If the file has 2 MiB or less, read all of it. Otherwise read the first line, at most 64 KiB, and the last 2 MiB. Drop the first partial line of the tail. Join the first line and the tail with `\n`.
7. Return `{path: data}`. Return `{}` on any `OSError`.

`_CodexParser`:

1. `CodexDriver.parser(req)` passes `requested_session=req.session_id`.
2. `finish(read_back)` finds the entry whose file name ends with `-<session id>.jsonl`. The session id is the `thread.started` id, or `requested_session` when there is none. The parser does no I/O.
3. The first line must be `{"type": "session_meta", "payload": {"id": <session id>, ...}}`. If it is not, ignore the bytes.
4. Ignore a last line without `\n`. Ignore lines that are not JSON objects.
5. The last `{"type": "event_msg", "payload": {"type": "token_count", "info": {...}}}` line that has a `last_token_usage` with integer `input_tokens`, `output_tokens`, and `reasoning_output_tokens` sets the value. `used = input + output - reasoning`. Ignore the line if `used < 0`.
6. `context_window` is `as_int(info["model_context_window"])` when it is above 0, else `None`.
7. `Facts.usage` is `replace(self._usage, context_used=used, context_window=window)` when a value exists, else `self._usage`.

Evidence: a local rollout file from codex-cli 0.173.0 has `token_count` events with `info.last_token_usage` (`input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens`, `reasoning_output_tokens`, `total_tokens`) and `info.model_context_window`. The v1 reader at commit `c58b3c2` used the same formula.

### Event flow for Codex

`turn.completed` still sends a `UsageUpdated` with turn totals and no context fields. After exit, the base sends one more `UsageUpdated` with the context fields when the rollout gives a value. `Result.usage` equals that last event.

## Errors and Edge Cases

- No rollout file, an unreadable file, a symlink, a wrong `session_meta` id, or no valid `token_count`: both context fields stay `None`. The run outcome does not change.
- Cancel and timeout: the hook still runs after the transport stops. A `token_count` from earlier in the run can give a value.
- Spawn failure: the hook does not run.
- A Codex `auth_failure` run with an empty `CODEX_HOME` has no rollout file, so both fields stay `None`.
- Resume: Codex can add to the rollout file of the first run, so the search can go to older day folders. The 10,000 entry limit bounds it.
- An Agy step with all counters 0 does not change `context_used`.
- A missing `reasoning_output_tokens` makes the line invalid, as in v1.

## Migration

`Result.usage.input` for Agy now includes cache reads. A caller that added `cache_read` to the Agy `input` counts cache reads two times after this change. Codex and Agy callers get `context_used` values where they got `None`. The release notes come from the Conventional Commit body. `README.md` and the v2 `DESIGN.md` non-goal line change to describe the post-exit rollout read.

## Testing

- Agy: replay tests on `agy/1.5.9/shell.stdout.jsonl` and the parser unit tests. Update the existing `input` assertions.
- Base: `tests/test_driver_base.py` tests for the hook call, the hook arguments, no hook call on spawn failure, the final `UsageUpdated`, and no extra event when the usage did not change.
- All drivers: a replay test proves that the last `UsageUpdated` equals `Result.usage` for every recorded Claude, Pi, and Agy fixture. So the base sends no extra event for these drivers.
- Codex: parser tests with built rollout bytes, and driver tests with a temporary `CODEX_HOME` and the fake CLI.
- Live evidence: re-record the Codex fixtures with codex-cli 0.173.0. Store a reduced and scrubbed `<scenario>.rollout.jsonl` with only the `session_meta` id and the `token_count` lines. Replay tests pass these bytes to `finish`.

## Risks and Open Questions

- Codex can write the last `token_count` after the process exits. Then the value is `None` or older. The live fixture shows the actual behavior.
- The rollout format is not a documented Codex contract. A format change makes the value `None`. It does not make the run fail.
- The search runs on the event loop. The entry limit bounds the time.
- If more than 2 MiB comes after the last `token_count`, the value is `None`.
