# Phase 2 Decision Notes

<!-- Created by the worker per worker-contract.md. Append one `## Task <M>` block per task. -->

## Task 1

### Decisions made
- Added `_HookParser` and `_HookDriver` subclasses in `tests/test_driver_base.py`. Existing `_Driver` and `_Parser` stay unchanged.
- The merge test reuses the `TEST_MODE=read_back` launch path so `Launch.read_back` bytes exist.

### Spec deviations
- none

### Tradeoffs accepted
- The merge test waits for the stubborn descendant cleanup, as the existing read-back test does. It takes about 3 s.

### Assumptions
- A missing executable path in `Launch.argv` gives `ErrorCode.MISSING_CLI`, not `SPAWN_FAILED`. The test run confirmed this.

### Follow-ups for human
- 3 of the 11 new tests pass before the implementation and guard against regressions: spawn failure skips the hook, no extra `UsageUpdated` for equal usage, no extra `UsageUpdated` for empty usage.

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py -q` -> `7 failed, 19 passed`. Failures are assertion errors, for example `assert [] == ['s2']` and `Right contains one more item: Usage(input=10, output=20, ..., context_used=30, ...)`.
  - GREEN: see Task 3.
- Root cause (bugfix only): none

## Task 2

### Decisions made
- Parsers come from `<Driver>().parser(Request(driver=cli, prompt="hello", cwd=tmp_path))`. `AgyDriver.parser` returns `AgyParser(requested_session=req.session_id)`.
- Scenarios come from `*.meta.json` globs of the four recorded sets. A second test checks that all 4 sets are discovered.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- `replay` does not run `CliDriver.run`, so it shows parser events only. The check covers parser usage consistency, as the prompt asks.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: not applicable. The test is a check over existing parsers, and the stop rule says it must pass without a driver change.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_usage_reconcile.py -q` -> `38 passed` (37 scenarios and 1 discovery test). The stop rule did not trigger.
- Root cause (bugfix only): none

## Task 3

### Decisions made
- `emit` records `seen_session_id` and `last_usage`. The hook runs inside the `try` block of `parser.finish`, guarded by `not outcome.spawn_failure`.
- The final `UsageUpdated` goes after the synthesized `MessageCompleted` events.

### Spec deviations
- none

### Tradeoffs accepted
- If the hook raises, `parser.finish` does not run and `facts` stays `Facts()`. This follows from the same `try` block that the design requires.

### Assumptions
- `ruff format` reformatted only the changed `driver.py` import block into a multi-line form.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: see Task 1.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> `64 passed`. `uv run ruff format`, `uv run ruff check --fix` (`All checks passed!`), and `uv run pyright` (`0 errors, 0 warnings, 0 informations`) also pass.
  - `git diff refs/plans/context-used-codex-agy/phase-02/base -- README.md src/coding_agent_cli/__init__.py` -> empty output.
- Root cause (bugfix only): none

# FIX batch 1 (review findings 1 to 3)

## Task F1

### Decisions made
- The hook runs in its own `try` block. On exception it sets `parser_error`. `parser.finish(read_back)` then runs with the bytes already in `read_back`.
- If `finish` also raises, the later error (`finish`) replaces the hook error. This matches the existing rule that a `finish` error replaces an earlier `parser_error`. A test covers it.
- Added `finished`, `fail_feed`, and `fail_finish` controls to `_HookParser` and `_HookDriver`, and a typed `hook_parsers` list for pyright.

### Spec deviations
- none

### Tradeoffs accepted
- A double failure reports only the `finish` error. The hook error text is lost in that case.

### Assumptions
- DESIGN.md "Base" steps 3 and 4 (ruling 2026-12-11) are the source of truth for this batch.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py -q` -> `3 failed, 24 passed`. `test_post_exit_hook_exception_gives_parser_error_and_keeps_finish_facts` and `test_finish_exception_after_hook_exception_reports_the_later_error` fail on `assert False` for `finished`. `test_final_usage_update_is_sent_after_parser_error` fails on a list comparison with one missing item `Usage(input=10, output=20, ...)`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> `65 passed`.
- Root cause (bugfix only): finding 1: `read_back.update(hook)` and `parser.finish` shared one `try` block, so a hook exception skipped `finish`. Finding 2: the final `UsageUpdated` had a `parser_error is None` condition that the updated design removes.

## Task F2

### Decisions made
- Removed the `parser_error is None` condition from the final `UsageUpdated` in `driver.py`.
- Replaced `test_no_final_usage_update_when_parser_failed` with `test_final_usage_update_is_sent_after_parser_error`. The parser fails in `feed_text` after it yields an early `UsageUpdated`. `finish` returns a different usage.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: see Task F1 (`test_final_usage_update_is_sent_after_parser_error`).
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> `65 passed`. `uv run ruff format ... && uv run ruff check ... && uv run pyright ...` on `driver.py` and `test_driver_base.py` -> `All checks passed!`, `0 errors, 0 warnings, 0 informations`.
- Root cause (bugfix only): see Task F1.

# FIX batch 2 (review findings 1 and 2)

## Task G1

### Decisions made
- The hook result is copied with `dict(...)` inside the hook `try` block. `read_back.update(extra)` runs in the `else` branch, so a partial `Mapping` never changes `read_back`.
- The regression test uses a custom `Mapping` that yields a replacement for the launch read-back path and raises `OSError` on the later key. `_HookDriver` gets `hook_result_for_tmp` so the test can name the launch path under the run `tmp`.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py -q` -> `2 failed, 26 passed`. `test_partial_hook_mapping_does_not_change_launch_read_back` fails on `assert False` from `b'replaced'.isdigit()`, because `finish` got `{.../recorded.pid: b'replaced'}`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> `66 passed`.
- Root cause (bugfix only): `dict.update(mapping)` applies each key as it reads it, so entries before the failing lookup replaced `Launch.read_back` bytes. The copy now completes before any merge.

## Task G2

### Decisions made
- When the hook and `finish` both fail, `parser_error` is `"<finish error>; post-exit read-back: <hook error>"`. When only the hook fails, `parser_error` is the plain hook error text.
- Renamed the double-failure test to `test_finish_exception_and_hook_exception_are_both_reported` and asserted the full combined text.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py -q` -> `test_finish_exception_and_hook_exception_are_both_reported` fails: expected text not in `'ValueError: finish drift'`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> `66 passed`. `uv run ruff format ... && uv run ruff check ... && uv run pyright ...` on `driver.py` and `test_driver_base.py` -> `All checks passed!`, `0 errors, 0 warnings, 0 informations`.
- Root cause (bugfix only): the `finish` handler overwrote `parser_error` and dropped the hook error.
