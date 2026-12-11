# Phase 1 Journal: Agy reports context_used and cache-inclusive input

<!-- Created by the worker per worker-contract.md. Append every block; keep earlier sections. -->

## META

- Plan: docs/plans/context-used-codex-agy/PLAN.md
- Implementation Profile: default
- Consultation Profile: default
- Review Profile: default
- Implementation Job: 157fb1f8-88de-4b51-b07d-a20ff8be99b8
- Review Job: 2153aba6-a4ee-46cd-91e2-65088f125dd3
- Fix Job: 1fc76a23-8b6b-4cf2-981f-fe5c91011c15
- Started: 2026-12-11T04:53:21.812Z
- Finished: 2026-12-11T04:58:09.318Z

## Implementation Response

<!-- Worker appends each full `# EXTERNAL RESPONSE` block here without overwriting prior blocks. -->

# EXTERNAL RESPONSE
## META
- Phase 1 / Started 2026-12-11T11:53:40+07:00 / Finished 2026-12-11T11:58:00+07:00 / Plan dir docs/plans/context-used-codex-agy
## SUMMARY
Agy `UsageUpdated` events and `Facts.usage` now carry `context_used` from the latest non-zero DONE step, and `input` includes `cache_read_tokens` in the step path and the cumulative result path.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| Modify | src/coding_agent_cli/_drivers/agy.py | Add `_context_used`, include cache reads in input totals, update evidence comment |
| Modify | tests/test_agy_driver.py | Update 2 usage tests, add 3 usage tests and a `_done_step` helper, import `Usage` |
| Modify | docs/plans/context-used-codex-agy/phase-01/notes.md | Add Task 1 and Task 2 blocks |
| Modify | docs/plans/context-used-codex-agy/phase-01/journal.md | Set Finished, add this response |
## NOTES
- phase-01/notes.md  (## Task 1, ## Task 2). Fresh check: `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py` -> 46 passed.
## SPEC COMPLIANCE
- Meets Spec? YES: replay of `agy/1.5.9/shell` gives input 20104, cache_read 7947, output 101, context_used 10182, context_window None. The last `UsageUpdated` equals `Result.usage`. An all-zero DONE step keeps `context_used`. No usage gives `Usage()`.
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

# EXTERNAL RESPONSE
## META
- Phase 1 FIX batch 1 / Started 2026-12-11T11:56:42+07:00 / Finished 2026-12-11T11:59:30+07:00 / Plan dir docs/plans/context-used-codex-agy
## SUMMARY
The step path now sets `context_used` when any of `input_tokens`, `cache_read_tokens`, and `output_tokens` is above 0, as the design rule requires, with a regression test.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| Modify | src/coding_agent_cli/_drivers/agy.py | Test each counter above 0 before assigning the sum to `_context_used` |
| Modify | tests/test_agy_driver.py | Add `test_parser_step_with_positive_counter_sets_context_used_despite_zero_sum` |
| Modify | docs/plans/context-used-codex-agy/phase-01/notes.md | Add FIX batch 1 block |
| Modify | docs/plans/context-used-codex-agy/phase-01/journal.md | Add this response |
## NOTES
- phase-01/notes.md  (## FIX batch 1). RED: 1 failed, 46 passed (`assert 150 == 0`). GREEN: 47 passed. `ruff format` left 2 files unchanged. `ruff check` passed.
## SPEC COMPLIANCE
- Meets Spec? YES: the reproduction now gives `context_used` 0, and all earlier Done When behaviors still pass in the 47 tests.
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

## Quality Review

<!-- Coordinator appends the independent review response here. -->

Review job `2153aba6-a4ee-46cd-91e2-65088f125dd3`, model gpt-6.2-sol, range `refs/plans/context-used-codex-agy/phase-01/base..8f6fd76`.

# CODE QUALITY REVIEW
- Status: FAIL
- Findings: blocking, src/coding_agent_cli/_drivers/agy.py:137, check whether any individual counter is positive before assigning the sum; non-blocking, tests/test_agy_driver.py:570, use cumulative result counters that differ from the step totals.
- Scope checked: src/coding_agent_cli/_drivers/agy.py and tests/test_agy_driver.py.

Triage:
- Finding 1, blocking: accepted. DESIGN.md says "If any of `input_tokens`, `cache_read_tokens`, and `output_tokens` is above 0". The code tested the sum, and `as_int` accepts negative integers. Fixed by job `1fc76a23-8b6b-4cf2-981f-fe5c91011c15` with a regression test. Closed without re-review: local logic fix with a regression test.
- Finding 2, non-blocking: accepted as debt, owner user. `test_parser_result_usage_keeps_context_used_from_last_step` uses result counters equal to the step totals, so it cannot tell replacement from retention.

Fresh checks after the fix, with `export VIRTUAL_ENV=;`:
- `uv run ruff format`: 122 files left unchanged.
- `uv run ruff check --fix`: All checks passed.
- `uv run pyright`: 0 errors, 0 warnings, 0 informations.
- `uv run pytest`: 403 passed, 1 skipped, 4 deselected.
- `uv run pytest tests/test_agy_driver.py`: 47 passed.

## Review Result

- Spec Status: PASS
- Quality Status: PASS_WITH_DEBT
- Debt: Agy cumulative result test uses counters equal to the step totals, owner user
- Rejected findings: 0

## Final Checkpoint

- Phase base ref: refs/plans/context-used-codex-agy/phase-01/base
- Phase implementation ref: refs/plans/context-used-codex-agy/phase-01/impl
- Plan commit ref: pending
- State checkpoint: temporary commit
