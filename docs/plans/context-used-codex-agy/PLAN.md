# Context Size for the Codex and Agy Drivers Plan

**Design:** [DESIGN.md](DESIGN.md)
**Context key:** `context-used-codex-agy`
**Base:** `refs/plans/context-used-codex-agy/base` (`f2b4f17`)
**Commit:** `feat(drivers): report context_used for the codex and agy drivers`

Commit body, used at consolidation:

```text
Codex and Agy results now report Usage.context_used, the tokens of the
latest model request plus its output. Codex reads the last token_count
event from its rollout file once after the process exits, and also
reports Usage.context_window. Agy uses the latest step usage.

Agy Usage.input now includes cache reads, as the Usage docstring
requires.

Closes #8
```

## Outcome & Scope

Goal: `Usage.context_used` for Codex and Agy has the same meaning as for Claude, in `UsageUpdated` events and in `Result.usage`. Agy `Usage.input` includes cache reads.

Preserved invariants:

- No runtime dependency.
- No driver adds a permission, approval, or sandbox-bypass flag.
- No prompt, argv, or environment value is logged.
- Every exit path kills the process tree and deletes temp files.
- Parsers stay synchronous and perform no I/O.
- `CliDriver.run` stays `@final`. The public API and the README signatures do not change.

Out of scope: the Claude and Pi drivers, `_transport.py`, `_platform.py`, `_classify.py`, rollout polling, rotation and compaction tracking, Codex model detection, an Agy context window, `CHANGELOG.md`, and `pytest -m live`.

## Baseline Evidence

Recorded at `f2b4f17` on 2026-12-11 with `export VIRTUAL_ENV=;`:

- `uv run ruff format --check`: 116 files already formatted.
- `uv run ruff check`: all checks passed.
- `uv run pyright`: 0 errors, 0 warnings, 0 informations.
- `uv run pytest`: 399 passed, 1 skipped, 4 deselected.

### Phase 1: Agy reports context_used and cache-inclusive input

**Phase Request:** Change `AgyParser` usage handling per `DESIGN.md` "Agy parser". Use cases: a DONE step with cache reads; a DONE step with all counters 0 after a non-zero step; the cumulative `result` usage after steps; a run with no usage.
**Goal:** Agy `UsageUpdated` events and `Facts.usage` carry `context_used` from the latest non-zero DONE step, and `input` includes `cache_read_tokens`.
**Depends on:** none
**Invariants & Boundaries:** Change only usage handling in `agy.py`. Do not change launch, session, tool, message, or error handling. `context_window` stays `None`. Do not use `thinking_tokens` or `total_tokens`. Do not change fixtures. Do not run the `agy` binary or `pytest -m live`.
**Files:**
- Modify: `src/coding_agent_cli/_drivers/agy.py`
- Modify: `tests/test_agy_driver.py`
**Tasks:**
1. Write failing tests in `tests/test_agy_driver.py`. Update `test_parser_structured_status_and_usage`: `input` is 130 and `context_used` is 150 for the step `{"input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 30}`, and `facts.usage.input` is 130. Update `test_replay_recorded_nonzero_cache_usage`: `input` is 20104 and `context_used` is 10182. Add a test where a DONE step with all counters 0 follows a non-zero step and `context_used` keeps the earlier value. Add a test where the cumulative `result` usage keeps `context_used` from the last step.
2. In `agy.py`, add `_context_used: int | None` to the parser state. In `_handle_usage`, add `cache_read_tokens` to the input total in both modes. In the step mode, set `_context_used = input_tokens + cache_read_tokens + output_tokens` when any of these three is above 0. Make `_build_usage` set `context_used`. Update the evidence comment at the old line 124.
**Acceptance Criteria:**
- Replay of `agy/1.5.9/shell` gives `Result.usage.input == 20104`, `cache_read == 7947`, `output == 101`, `context_used == 10182`, `context_window is None`.
- The last `UsageUpdated` in that replay equals `Result.usage`.
- An all-zero DONE step does not change `context_used`.
- A run with no usage gives `Usage()`.
**Reviewer Checklist:**
- `input` counts cache reads one time only, in both the step and the cumulative path.
- `context_used` never comes from the cumulative `result` usage.
- No change outside usage handling.
- Diff limited to the two listed files.
**Worker Checks:**
- `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py`
**Verification Checks:**
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix`
- `export VIRTUAL_ENV=; uv run pyright`
- `export VIRTUAL_ENV=; uv run pytest`

### Phase 2: Base post-exit read-back hook and final UsageUpdated

**Phase Request:** Add the private post-exit hook and the final `UsageUpdated` to `CliDriver.run` per `DESIGN.md` "Base". Use cases: a driver whose hook returns bytes that `finish` reads; the default hook; a spawn failure; a hook that raises; `Facts.usage` that differs from the last `UsageUpdated`; `Facts.usage` equal to the last `UsageUpdated`; empty `Facts.usage`.
**Goal:** Drivers can supply bytes that they read after exit, and the last `UsageUpdated` of a run always equals `Result.usage` when usage is known.
**Depends on:** Phase 1
**Invariants & Boundaries:** `run` stays `@final`. Do not change `Launch`, `Parser`, `Facts`, `__all__`, `README.md`, `_transport.py`, or any driver. The hook call is not inside the transport `cleanup_hook`. Event order stays: parser events, synthesized `MessageCompleted` events, the final `UsageUpdated`, then `RunCompleted`. Sequence numbers stay strictly increasing.
**Files:**
- Modify: `src/coding_agent_cli/driver.py`
- Modify: `tests/test_driver_base.py`
- Create: `tests/test_usage_reconcile.py`
**Interfaces:**
- Creates: `src/coding_agent_cli/driver.py`: `CliDriver._post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]`, default `{}`
**Tasks:**
1. Write failing tests in `tests/test_driver_base.py` with the existing `_Driver` and `_Parser` test classes or small subclasses. The hook gets the last `SessionIdentified.session_id`, or `req.session_id` when there is none. `finish` gets the hook bytes merged with `Launch.read_back` bytes. The hook is not called after a spawn failure. A hook exception gives a `parser_error` result and `finish` still runs. A final `UsageUpdated` comes before `RunCompleted` when `Facts.usage` differs from the last sent usage, also after a parser error. No extra `UsageUpdated` when they are equal or when `Facts.usage == Usage()`.
2. Create `tests/test_usage_reconcile.py`. For every scenario of `claude/2.1.296`, `pi/1.5.2`, `agy/1.5.9`, and `codex/0.169.0`, replay with `tests.replay.replay` and assert that the last `UsageUpdated` usage equals `Result.usage`, or that there is no `UsageUpdated` and `Result.usage == Usage()`. Discover scenarios from the `*.meta.json` files. Stop rule: if a fixture fails at this step, stop with `BLOCKED` and report the scenario and both values. Do not change a driver to make it pass.
3. Implement the hook and the reconciliation in `driver.py` per `DESIGN.md`. Add a one-line docstring to the hook that says it runs after exit and before `Parser.finish`.
**Acceptance Criteria:**
- All new tests pass.
- `test_usage_reconcile.py` passes for every scenario without a change to any driver.
- `git diff refs/plans/context-used-codex-agy/phase-02/base -- README.md src/coding_agent_cli/__init__.py` prints nothing.
**Reviewer Checklist:**
- The hook does not run on spawn failure and does not run inside the cleanup budget.
- `last_usage` and the session id come only from events that `emit` sent.
- The final `UsageUpdated` gets a sequence number through `emit`.
- `tmp` is still removed on every path.
- No public name added.
**Worker Checks:**
- `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py`
**Verification Checks:**
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix`
- `export VIRTUAL_ENV=; uv run pyright`
- `export VIRTUAL_ENV=; uv run pytest`

### Phase 3: Codex reads context from its rollout file after exit

**Phase Request:** Implement `CodexDriver._post_exit_read_back` and the rollout handling in `_CodexParser.finish` per `DESIGN.md` "Codex driver". Use cases: a new session found from `thread.started`; a resume with `req.session_id`; `CODEX_HOME` from `req.env`, from `os.environ`, and the home default; a file above 2 MiB; a symlinked `sessions` folder; a symlinked rollout file; a non-UUID session id; a wrong `session_meta` id; no `token_count`; a last line without a newline; missing `reasoning_output_tokens`; no `model_context_window`.
**Goal:** Codex `Result.usage` and the final `UsageUpdated` carry `context_used` and `context_window` from the last `token_count` of the session's rollout file.
**Depends on:** Phase 2
**Invariants & Boundaries:** `_CodexParser` performs no I/O. Never read `total_token_usage` for the context. Do not change launch argv or the stream parsing of other events. Do not log paths or environment values. Do not run the `codex` binary or `pytest -m live`. Tests must not read the real `~/.codex`: set `CODEX_HOME` or `HOME` to a temp folder.
**Files:**
- Modify: `src/coding_agent_cli/_drivers/codex.py`
- Modify: `tests/test_codex_driver.py`
**Interfaces:**
- Uses: `src/coding_agent_cli/driver.py`: `CliDriver._post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]` from Phase 2
**Tasks:**
1. Write failing parser tests in `tests/test_codex_driver.py` that call `finish` with built rollout bytes for each parser use case. Include a case where an earlier `token_count` has a larger value and the last one wins, and a case where `total_token_usage` differs from `last_token_usage`.
2. Write failing hook tests with a temp `CODEX_HOME` and `sessions/YYYY/MM/DD/rollout-<ts>-<id>.jsonl` files: the precedence of `req.env`, `os.environ`, and `Path.home()`; the newest-first search; the symlink cases; the non-UUID id; the 2 MiB tail read; an `OSError` gives `{}`. Add one end-to-end `CodexDriver().run` test with the fake CLI and a temp `CODEX_HOME` that asserts the final `UsageUpdated` and `Result.usage`.
3. Implement the hook and the parser change per `DESIGN.md`. Pass `requested_session=req.session_id` from `CodexDriver.parser`. Define a UUID pattern in `codex.py`; the only existing one is private to `agy.py`.
**Acceptance Criteria:**
- For rollout bytes whose last `token_count` has `input_tokens` 19288, `output_tokens` 80, `reasoning_output_tokens` 0, and `model_context_window` 258400, `Facts.usage.context_used == 19368` and `context_window == 258400`.
- Each failure use case gives `context_used is None` and `context_window is None` with the other usage fields unchanged.
- The end-to-end run emits a final `UsageUpdated` equal to `Result.usage`.
- Existing Codex replay tests pass unchanged.
**Reviewer Checklist:**
- The hook does not follow symlinks at any level and opens the file with `O_NOFOLLOW` where available.
- The search has the 10,000 entry limit and reads at most 64 KiB plus 2 MiB.
- `CODEX_HOME` precedence matches the design, and an empty value counts as not set.
- No path, environment value, or file content goes to a log or an exception message.
- Diff limited to the two listed files.
**Worker Checks:**
- `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py`
**Verification Checks:**
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix`
- `export VIRTUAL_ENV=; uv run pyright`
- `export VIRTUAL_ENV=; uv run pytest`

### Phase 4: Close review debt

**Phase Request:** Fix the three debt items that the Phase 1 to Phase 3 reviews recorded, at the user's request on 2026-12-11. Use cases: an Agy `result` usage with counters that differ from the step totals; a mid-stream parser failure followed by a hook exception; a rollout search that reaches the 10,000 entry limit.
**Goal:** No open review debt remains before the live recording phase.
**Depends on:** Phase 3
**Invariants & Boundaries:** Change only the behavior that each debt item names. Keep the Phase 2 ruling: when `finish` fails, its error comes first and the hook error follows. Keep the pre-existing rule that a `finish` error replaces an earlier mid-stream parser error. Do not change fixtures, docs, or other drivers. Do not run any coding-agent binary or `pytest -m live`.
**Files:**
- Modify: `tests/test_agy_driver.py`
- Modify: `src/coding_agent_cli/driver.py`
- Modify: `tests/test_driver_base.py`
- Modify: `src/coding_agent_cli/_drivers/codex.py`
- Modify: `tests/test_codex_driver.py`
**Tasks:**
1. In `tests/test_agy_driver.py`, change `test_parser_result_usage_keeps_context_used_from_last_step` so the `result` usage counters differ from the step totals. Assert that the result counters replace the totals and that `context_used` stays 260.
2. In `driver.py`, a hook exception must not replace an earlier mid-stream parser error. If `parser_error` is already set, append `"; post-exit read-back: " + hook_error`. Write the failing test first in `tests/test_driver_base.py`: a parser that fails in `feed_text` and a hook that raises give a diagnostic that contains both error texts, with the parser error first.
3. In `codex.py`, check the remaining entry budget before the search asks the `os.scandir` iterator for the next entry, in `_numeric_folders` and in the day-folder loop of `_find_rollout`. Write the failing test first in `tests/test_codex_driver.py` with a monkeypatched `os.scandir` whose iterator counts how many entries it gives: with a budget of N, the iterator gives at most N entries.
**Acceptance Criteria:**
- The Agy test fails if the `result` handler keeps the step totals.
- A mid-stream parser error followed by a hook exception reports both error texts, parser error first.
- The rollout search never takes more than 10,000 entries from `os.scandir` iterators in total.
**Reviewer Checklist:**
- Each change traces to one debt item.
- The Phase 2 error-order ruling still holds.
- The search still returns `{}` through `OSError` when the limit is reached and no match was found. A match already found in the current day folder is returned at the limit. Ruling 2026-12-11 after review `fd444b5b`.
**Worker Checks:**
- `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py tests/test_driver_base.py tests/test_codex_driver.py`
**Verification Checks:**
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix`
- `export VIRTUAL_ENV=; uv run pyright`
- `export VIRTUAL_ENV=; uv run pytest`

### Phase 5: Live Codex evidence, fixtures, and docs

**Phase Request:** Record Codex fixtures with codex-cli 0.173.0 that include a reduced rollout file per scenario, replay them through `finish`, and update the docs per `DESIGN.md` "Testing" and "Migration". This phase spends Codex tokens. The user approved live recording on 2026-12-11.
**Goal:** Recorded evidence proves the Codex context values, and the docs match the new behavior.
**Depends on:** Phase 4
**Invariants & Boundaries:** Do not run `pytest -m live`. Do not change any driver unless the stop rule applies. Keep the `codex/0.169.0` fixtures. The reduced rollout file has only a `session_meta` line with `{"type": "session_meta", "payload": {"id": <scrubbed id>}}` and `token_count` lines with `info.last_token_usage`, `info.total_token_usage`, and `info.model_context_window`. It has no prompt, instruction, path, or message text. Build these lines from integers and `Scrubber.map_id`. Do not pass them through `Scrubber.scrub_value`: `_is_secret_key` in `scripts/scrub_fixtures.py` treats `last_token_usage` and `total_token_usage` as secret keys. Stop rule: if a recorded rollout has no `token_count` after the run ends, or a replay gives a context value different from the last `token_count`, stop with `BLOCKED` and report the evidence. Do not edit docs in that case.
**Files:**
- Modify: `scripts/record_fixtures.py`
- Modify: `tests/test_record_fixtures.py`
- Modify: `tests/replay.py`
- Create: `tests/fixtures/recorded/codex/0.173.0/*` for every default Codex scenario, plus `<scenario>.rollout.jsonl` where a rollout file exists
- Modify: `tests/test_codex_driver.py`
- Modify: `tests/test_usage_reconcile.py`
- Modify: `tests/fixtures/recorded/FINDINGS.md`
- Modify: `README.md`
- Modify: `docs/plans/coding-agent-cli-v2/DESIGN.md`
- Modify, fix batch after review `0580a3f8`: `scripts/scrub_fixtures.py`, `tests/test_fixture_privacy.py`, and every committed fixture file under `tests/fixtures/recorded/` that holds a Cloudflare Ray ID or a provider request ID
**Interfaces:**
- Creates: `tests/replay.py`: `replay(parser: Parser, cli: str, version: str, scenario: str, *, root: Path = FIXTURES, text_delta_limit: int | None = None, read_back: Mapping[Path, bytes] | None = None) -> tuple[tuple[Event, ...], Result]`
**Tasks:**
1. In `scripts/record_fixtures.py`, after each Codex scenario, find the rollout file of the scenario's `thread.started` id under the real Codex home and write the reduced `<scenario>.rollout.jsonl`. Map the id with the same `Scrubber` as the stdout. Add unit tests for the reduction in `tests/test_record_fixtures.py`, including a test that no other key survives.
2. Run `export VIRTUAL_ENV=; uv run python scripts/record_fixtures.py --cli codex`. Confirm that `tests/fixtures/recorded/codex/0.173.0/` exists and that `uv run pytest tests/test_fixture_privacy.py` passes.
3. Add the `read_back` keyword to `tests.replay.replay` and pass it to `finish`. Add `codex/0.173.0` to the Codex replay test parameters. Add a replay test that passes each `<scenario>.rollout.jsonl` as read-back bytes and asserts `context_used` and `context_window` against the last `token_count` line of that file. Add `codex/0.173.0` to `tests/test_usage_reconcile.py`.
4. Update `FINDINGS.md` with the codex-cli 0.173.0 row and the rollout `token_count` shape. In `README.md`, replace the "Removed behavior" bullet so it says that Codex reads only the last `token_count` from its rollout file after exit, and state that `context_used` is the latest request plus its output and `context_window` is `None` when unknown. In the v2 `DESIGN.md`, mark the "Codex rollout file reading" non-goal as superseded by `docs/plans/context-used-codex-agy/DESIGN.md`.
**Acceptance Criteria:**
- `tests/fixtures/recorded/codex/0.173.0/plain.rollout.jsonl` exists, and its `session_meta` id equals the `thread_id` in `plain.stdout.jsonl`.
- Replay of each scenario that has a rollout file gives a non-`None` `context_used` equal to the formula on its last `token_count` line.
- `tests/test_fixture_privacy.py` passes over the new files.
- `tests/test_readme.py` passes.
**Reviewer Checklist:**
- Each rollout fixture has only the allowed keys.
- No prompt, path, user name, host name, or email in any new fixture.
- README text matches the implemented behavior and keeps the public signatures.
- `CHANGELOG.md` is unchanged.
**Worker Checks:**
- `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py tests/test_codex_driver.py tests/test_usage_reconcile.py tests/test_fixture_privacy.py tests/test_readme.py`
**Verification Checks:**
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix`
- `export VIRTUAL_ENV=; uv run pyright`
- `export VIRTUAL_ENV=; uv run pytest`
