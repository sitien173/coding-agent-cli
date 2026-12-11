# Phase 3 Journal: Codex reads context from its rollout file after exit

<!-- Created by the worker per worker-contract.md. Append every block; keep earlier sections. -->

## META

- Plan: docs/plans/context-used-codex-agy/PLAN.md
- Implementation Profile: default
- Consultation Profile: default
- Review Profile: default
- Implementation Job: b95fc288-369f-46e6-b21e-bd2355c8da9d
- Review Job: 8021136b-e2c1-4838-8312-45d69b1c7ed8, 3ae4c763-24ce-42d3-9bd8-2ddde6922c57
- Fix Job: 6c3962c7-7cb8-4786-883f-ce53fe3e8610
- Started: 2026-12-11T05:52:28.841Z
- Finished: 2026-12-11T06:02:12.448Z

## Implementation Response

<!-- Worker appends each full `# EXTERNAL RESPONSE` block here without overwriting prior blocks. -->

# EXTERNAL RESPONSE
## META
- Phase: 3 / Started: 2026-12-11T05:52:28.841Z / Finished: 2026-12-11T05:55:30.000Z / Plan dir: docs/plans/context-used-codex-agy
## SUMMARY
Codex now reads `context_used` and `context_window` from the last usable `token_count` line of its rollout file after the process exits, through a new `CodexDriver._post_exit_read_back` and a `finish` that parses the bytes.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| Modify | src/coding_agent_cli/_drivers/codex.py | Hook override, rollout search and bounded read, `requested_session` parser argument, rollout parsing in `finish` |
| Modify | tests/test_codex_driver.py | Parser, hook, and end-to-end tests |
| Modify | docs/plans/context-used-codex-agy/phase-03/notes.md | Task 1, 2, 3 blocks |
| Modify | docs/plans/context-used-codex-agy/phase-03/journal.md | META finish time and this response |
## NOTES
- phase-03/notes.md (## Task 1, ## Task 2, ## Task 3)
- Fresh check: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> 99 passed. Existing Codex replay tests are in that run and pass unchanged.
- Also run after the change: `uv run ruff format`, `uv run ruff check --fix`, `uv run pyright` -> clean.
## SPEC COMPLIANCE
- Meets Spec? YES
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

# EXTERNAL RESPONSE
## META
- Phase: 3 (FIX batch 1) / Started: 2026-12-11T05:58:39Z / Finished: 2026-12-11T06:00:30Z / Plan dir: docs/plans/context-used-codex-agy
## SUMMARY
All 6 accepted findings are fixed in `codex.py`, and each has a regression test that failed before the fix and passes now.
## FILES MODIFIED
| Action | Path | Change |
|---|---|---|
| Modify | src/coding_agent_cli/_drivers/codex.py | `O_NONBLOCK` open flag, header and tail boundary rules, `RecursionError` catch, relative `CODEX_HOME` from `req.cwd`, home lookup errors, case-insensitive session id |
| Modify | tests/test_codex_driver.py | 10 new test cases for the 6 findings |
| Modify | docs/plans/context-used-codex-agy/phase-03/notes.md | FIX batch 1 section |
| Modify | docs/plans/context-used-codex-agy/phase-03/journal.md | This response |
## NOTES
- phase-03/notes.md (## FIX batch 1, Task 1 to Task 6)
- Fresh checks: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> 109 passed. `uv run ruff format`, `uv run ruff check`, and `uv run pyright` on the two files -> clean.
- The RED failures for the `RecursionError` test and the `Path.home` test are unhandled exceptions, not `assert` lines. Both are recorded in notes.md.
## SPEC COMPLIANCE
- Meets Spec? YES
## CLARIFICATIONS NEEDED
None
## NEXT
TASK_COMPLETE

## Quality Review

<!-- Coordinator appends the independent review response here. -->

Review job `8021136b-e2c1-4838-8312-45d69b1c7ed8`, model gpt-6.2-sol, range `refs/plans/context-used-codex-agy/phase-03/base..f63fed6`.

# CODE QUALITY REVIEW
- Status: FAIL
- Findings: blocking codex.py:548 symlink traversal through every path component; blocking codex.py:210 nonblocking open; blocking codex.py:218 header and tail boundaries; blocking codex.py:228 RecursionError; blocking codex.py:155 relative CODEX_HOME; blocking codex.py:546 home lookup failure; blocking codex.py:34 uppercase UUID; non-blocking codex.py:163 entry cap checked one entry late.

Triage:
- Finding 1, blocking: rejected. Ruling: DESIGN.md "Codex driver" refuses symlinks for `sessions`, the date folders, and the rollout file only. A symlinked `CODEX_HOME` or parent is a legitimate user setup. The check-then-open race needs write access to the user's own Codex home. No design change.
- Finding 2, blocking, plan conflict: accepted. Ruling: add `O_NONBLOCK` where available. This adds to the design flags and does not change behavior for regular files.
- Finding 3, blocking: accepted. Reproduced by the reviewer with mocked reads.
- Finding 4, blocking: accepted. `json.loads` can raise `RecursionError`.
- Finding 5, blocking: accepted. The Codex child runs in `req.cwd`, so a relative home resolves from there.
- Finding 6, blocking: accepted. The design says the hook returns `{}` on failure.
- Finding 7, blocking: accepted. An uppercase UUID is a UUID.
- Finding 8, non-blocking: accepted as debt, owner user.

Fix job `6c3962c7-7cb8-4786-883f-ce53fe3e8610`, checkpoint c2df555.

Re-review job `3ae4c763-24ce-42d3-9bd8-2ddde6922c57`, model gpt-6.2-sol, range `f63fed6..c2df555`.

# CODE QUALITY REVIEW
- Status: FAIL
- Findings: blocking codex.py:191 and codex.py:348, compare the UUID suffix case-insensitively on both sides; blocking codex.py:229, tail-boundary probe reads one byte over the cap.

Triage:
- Re-review finding 1, blocking: rejected. Evidence: none of the 1,450 local codex-cli rollout file names contains an uppercase UUID, so Codex writes lowercase names. The session ID from the request is normalized to lowercase.
- Re-review finding 2, blocking, plan conflict: rejected. Ruling: the approved fix prompt for finding 2 of review 8021136b set the budget to "64 KiB plus 2 MiB plus that one byte". The extra byte is the boundary probe.

Fresh checks at c2df555, with `export VIRTUAL_ENV=;`:
- `uv run ruff format`: 129 files left unchanged.
- `uv run ruff check --fix`: All checks passed.
- `uv run pyright`: 0 errors, 0 warnings, 0 informations.
- `uv run pytest`: 511 passed, 1 skipped, 4 deselected.
- `uv run pytest tests/test_codex_driver.py`: 109 passed.

## Review Result

- Spec Status: PASS
- Quality Status: PASS_WITH_DEBT
- Debt: the rollout search checks the 10,000 entry limit one entry late, owner user
- Rejected findings: 3

## Final Checkpoint

- Phase base ref: refs/plans/context-used-codex-agy/phase-03/base
- Phase implementation ref: refs/plans/context-used-codex-agy/phase-03/impl
- Plan commit ref: pending
- State checkpoint: temporary commit
