# Phase 2 Journal: Base post-exit read-back hook and final UsageUpdated

<!-- Created by the worker per worker-contract.md. Append every block; keep earlier sections. -->

## META

- Plan: docs/plans/context-used-codex-agy/PLAN.md
- Implementation Profile: default
- Consultation Profile: default
- Review Profile: default
- Implementation Job: ed57fa13-973f-4c33-b1cf-d63f6552d9ab
- Review Job: 41df49a7-de7f-44f6-adae-6c49d19ab1cb, e0cf8270-69e6-4840-bfc0-c81998d58197, 5ddbdd97-87a8-4cd2-ad55-e18c46ae25b4
- Fix Jobs: 3e080e55-8027-4747-a510-489391dd35f4, c70a10cd-689c-496b-8bfd-455b1eec3d04
- Started: 2026-12-11T05:36:40.956Z
- Finished: 2026-12-11T05:50:43.781Z

## Implementation Response

<!-- Worker appends each full `# EXTERNAL RESPONSE` block here without overwriting prior blocks. -->

# EXTERNAL RESPONSE
## META
- Phase: 2 / Started: 2026-12-11T05:36:40.956Z / Finished: 2026-12-11T05:39:00Z / Plan dir: docs/plans/context-used-codex-agy
## SUMMARY
`CliDriver` now has a private `_post_exit_read_back` hook, and `CliDriver.run` sends one final `UsageUpdated` before `RunCompleted` when `Facts.usage` is known and differs from the last sent usage.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| modify | src/coding_agent_cli/driver.py | Add `_post_exit_read_back`, record last session and usage in `emit`, call the hook before `finish`, send the final `UsageUpdated` |
| modify | tests/test_driver_base.py | Add 11 tests for the hook and the final event |
| create | tests/test_usage_reconcile.py | Replay 37 recorded scenarios and check last `UsageUpdated` against `Result.usage` |
| modify | docs/plans/context-used-codex-agy/phase-02/notes.md | Add Task 1 to Task 3 blocks |
| modify | docs/plans/context-used-codex-agy/phase-02/journal.md | Fill META Finished and add this response |
## NOTES
- phase-02/notes.md (## Task 1, ## Task 2, ## Task 3)
- Fresh check: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> 64 passed
- Fresh check: `uv run ruff format`, `uv run ruff check --fix`, `uv run pyright` -> clean
- Fresh check: `git diff refs/plans/context-used-codex-agy/phase-02/base -- README.md src/coding_agent_cli/__init__.py` -> empty
## SPEC COMPLIANCE
- Meets Spec? YES: all `Done When` items pass, and the reconcile test passes for every scenario without a driver change.
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

# EXTERNAL RESPONSE
## META
- Phase: 2 (FIX batch 1) / Started: 2026-12-11T05:41:00Z / Finished: 2026-12-11T05:44:30Z / Plan dir: docs/plans/context-used-codex-agy
## SUMMARY
The post-exit hook now runs in its own `try` block so `parser.finish` still runs after a hook error, and the final `UsageUpdated` is sent also after a parser error.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| modify | src/coding_agent_cli/driver.py | Hook in its own `try` block, `finish` always runs, remove `parser_error is None` condition from the final `UsageUpdated` |
| modify | tests/test_driver_base.py | Update hook-exception test, add double-failure test, replace parser-failed test with a `feed_text` failure test that expects the final `UsageUpdated` |
| modify | docs/plans/context-used-codex-agy/phase-02/notes.md | Append FIX batch 1 (Task F1, Task F2) |
| modify | docs/plans/context-used-codex-agy/phase-02/journal.md | Append this response |
## NOTES
- phase-02/notes.md (## Task F1, ## Task F2)
- Fresh check: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> 65 passed
- Fresh check: `uv run ruff format`, `uv run ruff check`, `uv run pyright` on `driver.py` and `tests/test_driver_base.py` -> clean
## SPEC COMPLIANCE
- Meets Spec? YES: findings 1 to 3 are fixed with RED to GREEN evidence, and the affected checks pass.
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

# EXTERNAL RESPONSE
## META
- Phase: 2 (FIX batch 2) / Started: 2026-12-11T05:46:00Z / Finished: 2026-12-11T05:48:40Z / Plan dir: docs/plans/context-used-codex-agy
## SUMMARY
The driver copies the hook result into a new `dict` before it merges into `read_back`, and a double failure now reports the `finish` error followed by the hook error.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| modify | src/coding_agent_cli/driver.py | Copy hook result with `dict(...)` before the merge, combine `finish` and hook errors in `parser_error` |
| modify | tests/test_driver_base.py | Add partial-`Mapping` regression test, update double-failure test to assert both error texts |
| modify | docs/plans/context-used-codex-agy/phase-02/notes.md | Append FIX batch 2 (Task G1, Task G2) |
| modify | docs/plans/context-used-codex-agy/phase-02/journal.md | Append this response |
## NOTES
- phase-02/notes.md (## Task G1, ## Task G2)
- Fresh check: `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py` -> 66 passed
- Fresh check: `uv run ruff format`, `uv run ruff check`, `uv run pyright` on `driver.py` and `tests/test_driver_base.py` -> clean
## SPEC COMPLIANCE
- Meets Spec? YES: findings 1 and 2 are fixed with RED to GREEN evidence, and the affected checks pass.
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

## Quality Review

<!-- Coordinator appends the independent review response here. -->

Review job `41df49a7-de7f-44f6-adae-6c49d19ab1cb`, model gpt-6.2-sol, range `refs/plans/context-used-codex-agy/phase-02/base..5bb098a`.

# CODE QUALITY REVIEW
- Status: FAIL
- Findings: blocking, driver.py:286, preserve parser facts when read-back fails; blocking, driver.py:292, reconcile known usage after a parser error or narrow the phase guarantee; non-blocking, test_driver_base.py:468, exercise the parser-error guard with nonempty final usage; non-blocking, phase-02/journal.md:29 and phase-02/notes.md:21, correct the new-test count from 11 to 10.

Triage:
- Finding 1, blocking, plan conflict: accepted. Ruling, approved by the user on 2026-12-11: the hook runs in its own `try` block and `finish` still runs. DESIGN.md "Base" step 3 updated.
- Finding 2, blocking, plan conflict: accepted. Ruling, approved by the user on 2026-12-11: remove the parser-error guard on the final `UsageUpdated`. DESIGN.md "Base" step 4 and PLAN.md Phase 2 task 1 updated.
- Finding 3, non-blocking: accepted. The fix batch adds a test with a mid-stream parser failure and nonempty final usage.
- Finding 4, non-blocking: accepted. Correction: the implementation added 10 test functions to `tests/test_driver_base.py`, not 11. Collected count is 26.

Fix job `3e080e55-8027-4747-a510-489391dd35f4`, checkpoint 56e5fdf. Checks: ruff format 126 unchanged, ruff check passed, pyright 0 errors, pytest 452 passed 1 skipped 4 deselected, targeted 65 passed.

Re-review job `e0cf8270-69e6-4840-bfc0-c81998d58197`, model gpt-6.2-sol, range `5bb098a..56e5fdf`.

# CODE QUALITY REVIEW
- Status: FAIL
- Findings: blocking, driver.py:286, materialize the hook mapping before merging it so a failed read cannot overwrite existing bytes; non-blocking, driver.py:292, retain both diagnostics when the hook and `finish` fail.

Triage:
- Re-review finding 1, blocking, plan conflict: accepted. `read_back.update(...)` can apply part of a hook `Mapping` before a later lookup raises. DESIGN.md says `finish` "still runs with the bytes already in `read_back`". The one automatic fix cycle is used, so handover is BLOCKED for the user.
- Re-review finding 2, non-blocking: accepted. The user approved a second fix cycle on 2026-12-11 for both findings.

Second fix job `c70a10cd-689c-496b-8bfd-455b1eec3d04`, checkpoint ef0a9a2.

Re-review job `5ddbdd97-87a8-4cd2-ad55-e18c46ae25b4`, model gpt-6.2-sol, range `689b858..ef0a9a2`.

# CODE QUALITY REVIEW
- Status: PASS
- Findings: None.
- Scope checked: src/coding_agent_cli/driver.py and tests/test_driver_base.py.

Fresh checks at ef0a9a2, with `export VIRTUAL_ENV=;`:
- `uv run ruff format`: 126 files left unchanged.
- `uv run ruff check --fix`: All checks passed.
- `uv run pyright`: 0 errors, 0 warnings, 0 informations.
- `uv run pytest`: 453 passed, 1 skipped, 4 deselected.
- `uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py`: 66 passed.
- `git diff refs/plans/context-used-codex-agy/phase-02/base -- README.md src/coding_agent_cli/__init__.py`: empty.

Coordinator observation, recorded as debt: when a mid-stream parser failure has set `parser_error` and the hook then raises, `parser_error = hook_error` replaces the earlier parser error text.

## Review Result

- Spec Status: PASS
- Quality Status: PASS
- Debt: a hook exception replaces an earlier mid-stream parser error text in `parser_error`, owner user
- Rejected findings: 0

## Final Checkpoint

- Phase base ref: refs/plans/context-used-codex-agy/phase-02/base
- Phase implementation ref: refs/plans/context-used-codex-agy/phase-02/impl
- Plan commit ref: pending
- State checkpoint: temporary commit
