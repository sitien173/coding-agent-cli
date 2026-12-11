# Phase 4 Decision Notes

<!-- Created by the worker per worker-contract.md. Append one `## Task <M>` block per task. -->

## Task 1

### Decisions made
- Changed the `result` usage in `test_parser_result_usage_keeps_context_used_from_last_step` to `{"input_tokens": 500, "output_tokens": 40, "cache_read_tokens": 300}`. Asserts are `input == 800`, `output == 40`, `cache_read == 300`, `context_used == 260`.
- RED used a temporary local edit of `src/coding_agent_cli/_drivers/agy.py` that turned the `cumulative` branch into `pass`. The file was restored from a backup. `git diff` shows no change in `agy.py`.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- The pre-existing test passed against step totals, so the RED check needs the variant that keeps step totals. The new counters differ from the step totals (input 380, output 30, cache_read 230).

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `uv run pytest tests/test_agy_driver.py -k keeps_context_used_from_last_step` with the temporary variant -> `assert 380 == 800` at `usage_events[0].usage.input == 800`, `1 failed, 46 deselected`
  - GREEN: `uv run pytest tests/test_agy_driver.py -k keeps_context_used_from_last_step` on the restored code -> `1 passed, 46 deselected`
- Root cause (bugfix only): none

## Task 2

### Decisions made
- Added `test_mid_stream_parser_error_and_hook_exception_are_both_reported` in `tests/test_driver_base.py`. It uses `fail_feed` and `hook_error` of `_HookDriver`.
- In `driver.py`, when the hook raises, `parser_error` is the hook error if no earlier parser error exists. Otherwise it is `f"{parser_error}; post-exit read-back: {hook_error}"`.
- The `finish` failure branch is unchanged. It still replaces an earlier `parser_error`.

### Spec deviations
- none

### Tradeoffs accepted
- If `finish` also fails, its error replaces the combined text. This keeps the rule that a `finish` error replaces an earlier mid-stream error.

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `uv run pytest tests/test_driver_base.py -k mid_stream_parser_error` -> `AssertionError: assert 'ValueError: feed drift; post-exit read-back: OSError: read-back drift' in 'OSError: read-back drift'`, `1 failed, 28 deselected`
  - GREEN: `uv run pytest tests/test_driver_base.py` -> `29 passed`
- Root cause (bugfix only): `parser_error = hook_error` in `CliDriver.run` replaced the mid-stream error set by `on_line`. Reproduced by the new test.

## Task 3

### Decisions made
- Added `test_hook_rollout_search_never_takes_more_entries_than_budget` in `tests/test_codex_driver.py`. A fake `os.scandir` gives numeric folder entries from a shared counter. `_ROLLOUT_MAX_ENTRIES` is set to 10. The test uses a temp `CODEX_HOME`, so it never reads `~/.codex`.
- Added helper `_budgeted` in `_drivers/codex.py`. It checks `budget[0] <= 0` before each `next()` and raises `OSError("rollout search limit reached")`. `_numeric_folders` and `_find_rollout` both use it. Added the `Iterator` import.

### Spec deviations
- none

### Tradeoffs accepted
- A search that sees exactly the budget number of entries now raises the limit error. The check runs before the next take, so it cannot tell whether the iterator is exhausted. The prompt requires this order.
- One helper serves two call sites. This avoids two copies of the check.

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `uv run pytest tests/test_codex_driver.py -k never_takes_more` -> `assert 11 <= 10` at `assert 0 < given <= budget`, `1 failed, 109 deselected`
  - GREEN: `uv run pytest tests/test_codex_driver.py` -> `110 passed`
- Root cause (bugfix only): `for entry in entries:` takes an entry before the budget check, so the iterator gives budget + 1 entries. Reproduced by the new test.

## Final checks
- `uv run ruff format` -> `132 files left unchanged`
- `uv run ruff check --fix` -> `All checks passed!`
- `uv run pyright` -> `0 errors, 0 warnings, 0 informations`
- `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py tests/test_driver_base.py tests/test_codex_driver.py` -> `186 passed`

## FIX batch 1

### Task F1: match on the last allowed day entry

#### Decisions made
- In `_find_rollout`, the day-folder loop catches `OSError` from `_budgeted`. If `names` holds a match, the loop ends and `_find_rollout` returns `os.path.join(day.path, max(names))`. If `names` is empty, the error is re-raised, so the hook still gives `{}`. No further entry is taken from the iterator.
- Added `test_hook_rollout_match_on_last_allowed_entry_is_returned`. Budget is 8: 3 folder entries and 5 day entries, the matching rollout is last. The test uses a real rollout file and a fake `os.scandir` with fixed listings.
- Added `test_hook_rollout_no_match_at_limit_gives_empty`. Budget is 8, 5 non-matching day entries.

#### Spec deviations
- none

#### Tradeoffs accepted
- The `except OSError` also covers an `OSError` from `entry.is_file`. In that case a match already in `names` is returned. A match is added only after `is_file` succeeds, so the returned file is valid.

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `uv run pytest tests/test_codex_driver.py -k "rollout_search_never or last_allowed or no_match_at_limit"` -> `test_hook_rollout_match_on_last_allowed_entry_is_returned` fails on `assert {} == {PosixPath('.../rollout-2026-12-11T00-00-00-0199a213-81c0-7800-8aa1-bbab2a035a02.jsonl'): ...}`, `1 failed, 2 passed, 109 deselected`
  - GREEN: `uv run pytest tests/test_codex_driver.py` -> `112 passed`
- `test_hook_rollout_no_match_at_limit_gives_empty` checks existing correct behavior. It passed before the fix and passes after it.

### Task F2: day-folder budget test

#### Decisions made
- Replaced the fake in `test_hook_rollout_search_never_takes_more_entries_than_budget`. Year, month, and day listings are now finite: one entry each for year, month, and day, then 50 day files. Budget is 10, so the budget runs out in the day-file iterator.
- Added helpers `_ListedEntries` and `_patch_scandir`. They count entries per scan. The test asserts `len(given) == 4`, `sum(given) <= budget`, and a result of `{}`.
- The two F1 tests use the same helpers.

#### Spec deviations
- none

#### Tradeoffs accepted
- none

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: the test checks existing correct behavior, because the earlier batch already fixed the loop. To show that it covers the day loop, a temporary variant put the old `for entry in entries:` count-then-check loop back in the day loop. `uv run pytest tests/test_codex_driver.py -k rollout_search_never` -> `assert 11 <= 10`, `where 11 = sum([1, 1, 1, 8])`, `1 failed, 111 deselected`. The variant was restored from a backup before the fix.
  - GREEN: `uv run pytest tests/test_codex_driver.py` -> `112 passed`
- Root cause (bugfix only): none

### Affected checks
- `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `112 passed`
- `uv run ruff format src/coding_agent_cli/_drivers/codex.py tests/test_codex_driver.py` -> `2 files left unchanged`
- `uv run ruff check src/coding_agent_cli/_drivers/codex.py tests/test_codex_driver.py` -> `All checks passed!`
- `uv run pyright src/coding_agent_cli/_drivers/codex.py tests/test_codex_driver.py` -> `0 errors, 0 warnings, 0 informations`
