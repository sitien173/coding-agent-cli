# Phase 1 Decision Notes

<!-- Created by the worker per worker-contract.md. Append one `## Task <M>` block per task. -->

## Task 1

### Decisions made
- Updated `test_parser_structured_status_and_usage` and `test_replay_recorded_nonzero_cache_usage` to the new values.
- Added `_done_step` helper and 3 tests: all-zero DONE step, cumulative result after steps, no usage gives `Usage()`.
- Imported `Usage` from `coding_agent_cli` in `tests/test_agy_driver.py`.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- The cumulative test uses step totals input 150, output 30, cache_read 230, and result totals equal to those, so `input` 380 is result `input_tokens` 150 plus `cache_read_tokens` 230.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py` -> 4 failed, 42 passed. Failures: `assert None == 150` (context_used), `assert 150 == 380` (cumulative input), plus the structured-usage and replay tests on the new expected values.
  - GREEN: see Task 2.
- Root cause (bugfix only): none

## Task 2

### Decisions made
- Added `self._context_used`. `_build_usage` passes it as `context_used`.
- `_handle_usage` adds `cache_read_tokens` to the input total in both modes.
- In step mode, `_context_used` is set to input + cache_read + output only when that sum is above 0. An all-zero step leaves it unchanged. The cumulative path never sets it.
- Replaced the evidence comment with one that states `input_tokens` excludes `cache_read_tokens`, citing `shell.stdout.jsonl:13`.

### Spec deviations
- none

### Tradeoffs accepted
- The condition "any of the three above 0" is coded as "sum above 0". Both are equal for non-negative counters.

### Assumptions
- none

### Follow-ups for human
- I did not run `ruff format`, `ruff check`, or `pyright`. The prompt assigns them to the Coordinator. The new test code may need `ruff format`.

### Test evidence
- RED -> GREEN:
  - RED: see Task 1.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py` -> 46 passed in 0.54s.
- Root cause (bugfix only): none

## FIX batch 1

### Decisions made
- Replaced the sum test `step_context > 0` with `any(v is not None and v > 0 for v in (raw_in, cache_read, raw_out))` in `_handle_usage` step mode. The assigned value is unchanged: `(raw_in or 0) + (cache_read or 0) + (raw_out or 0)`.
- Added `test_parser_step_with_positive_counter_sets_context_used_despite_zero_sum` in `tests/test_agy_driver.py`.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- A negative counter is a malformed value. The design rule still applies, so one positive counter sets `context_used` even when the sum is 0 or negative.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py` -> 1 failed, 46 passed. Failure: `assert 150 == 0` on `usage_events[0].usage.context_used`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py` -> 47 passed in 0.28s.
  - `export VIRTUAL_ENV=; uv run ruff format src/coding_agent_cli/_drivers/agy.py tests/test_agy_driver.py && uv run ruff check src/coding_agent_cli/_drivers/agy.py tests/test_agy_driver.py` -> 2 files left unchanged, All checks passed.
- Root cause (bugfix only): The step path tested the sum of the counters, not each counter. A negative counter can bring the sum to 0 or below while another counter is above 0. Reproduced by step 1 (100, 20, 30) then step 2 (input 10, output 0, cache_read -10): `context_used` stayed 150, the rule requires 0.
