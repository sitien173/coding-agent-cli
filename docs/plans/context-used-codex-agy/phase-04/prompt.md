# Phase 4: Close review debt

## Goal & Outcome
- Plan Goal: `Usage.context_used` for Codex and Agy has the same meaning as for Claude, in `UsageUpdated` events and in `Result.usage`.
- Phase Outcome: The three debt items from the Phase 1 to Phase 3 reviews are fixed, each with a test.

## Context & Architecture
- Code root: `/home/ngosi/projects/coding-agent-cli` | Records root: `/home/ngosi/projects/coding-agent-cli` | Branch: `main` | Base: `refs/plans/context-used-codex-agy/phase-04/base`
- Prior State: Phases 1 to 3 are done. Full suite: 511 passed, 1 skipped, 4 deselected.
- Code Context:
  - Debt 1, `tests/test_agy_driver.py` `test_parser_result_usage_keeps_context_used_from_last_step`: two DONE steps `{"input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 30}` and `{"input_tokens": 50, "output_tokens": 10, "cache_read_tokens": 200}`, then a `result` with usage `{"input_tokens": 150, "output_tokens": 30, "cache_read_tokens": 230}`. These equal the step totals, so the test passes also if the `result` handler keeps the step totals. `AgyParser._handle_usage` with `cumulative=True` sets `input = input_tokens + cache_read_tokens`, `output = output_tokens`, `cache_read = cache_read_tokens`, and keeps `context_used`.
  - Debt 2, `src/coding_agent_cli/driver.py` in `CliDriver.run`, current code:
```python
                    except _CallerFailure as exc:
                        raise exc.original from None
                    hook_error: str | None = None
                    if not outcome.spawn_failure:
                        try:
                            extra = dict(self._post_exit_read_back(req, seen_session_id or req.session_id))
                        except Exception as exc:
                            hook_error = f"{type(exc).__name__}: {exc}"
                            parser_error = hook_error
                        else:
                            read_back.update(extra)
                    try:
                        facts = parser.finish(read_back)
                    except Exception as exc:
                        parser_error = f"{type(exc).__name__}: {exc}"
                        if hook_error is not None:
                            parser_error += f"; post-exit read-back: {hook_error}"
                    for entity_id in open_messages:
                        await emit(MessageCompleted(entity_id=entity_id))
```
    `parser_error` can already hold a mid-stream parser error from `on_line` before this block. Then `parser_error = hook_error` replaces it.
  - Debt 3, `src/coding_agent_cli/_drivers/codex.py`: `_numeric_folders(folder, budget)` and the day-folder loop in `_find_rollout(sessions, session_id)` iterate `os.scandir` with `for entry in entries:`, then decrement `budget[0]` and raise `OSError("rollout search limit reached")` when it is below 0. So the iterator gives one entry more than the budget before the search stops. `_ROLLOUT_MAX_ENTRIES = 10_000`. `CodexDriver._post_exit_read_back` turns the `OSError` into `{}`.
- Interfaces: none new.

## Invariants & Boundaries
- Preserve: Phase 2 ruling: when `finish` fails, its error comes first and `"; post-exit read-back: " + hook_error` follows. The pre-existing rule that a `finish` error replaces an earlier mid-stream parser error stays. The limit still ends the search through `OSError` and gives `{}`.
- Out of Scope: fixtures, docs, other drivers, `tests/replay.py`, `scripts/`. Do not run any coding-agent binary or `pytest -m live`. Tests must not read the real `~/.codex`.

## Files
Allowed production and test paths:
- `tests/test_agy_driver.py` (modify: debt 1 test)
- `src/coding_agent_cli/driver.py` (modify: debt 2)
- `tests/test_driver_base.py` (modify: debt 2 test)
- `src/coding_agent_cli/_drivers/codex.py` (modify: debt 3)
- `tests/test_codex_driver.py` (modify: debt 3 test)

Worker-owned phase records:
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-04/notes.md` (append `## Task <M>` blocks)
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-04/journal.md` (append `# EXTERNAL RESPONSE` under `## Implementation Response`)

Read-only / Forbidden:
- Do not edit `PLAN.md`, `DESIGN.md`, `.handover.md`, `prompt.md`, other phases, dependencies, or secrets.

## Tasks
- task-1: Change the `result` usage in `test_parser_result_usage_keeps_context_used_from_last_step` to counters that differ from the step totals, for example `{"input_tokens": 500, "output_tokens": 40, "cache_read_tokens": 300}`. Assert `input == 800`, `output == 40`, `cache_read == 300`, `context_used == 260`. Show RED evidence by a temporary local change that makes the cumulative path keep the totals, or explain in notes.md why the new assertions fail against that variant. Do not commit that variant.
- task-2: Write a failing test in `tests/test_driver_base.py`: a parser that fails in `feed_text` and a driver hook that raises give a result diagnostic that contains the parser error text first and the hook error text after `"; post-exit read-back: "`. Then change `driver.py`: when the hook raises and `parser_error` is already set, append `"; post-exit read-back: " + hook_error`. Otherwise keep the current behavior. Existing error-order tests must pass unchanged.
- task-3: Write a failing test in `tests/test_codex_driver.py` with a monkeypatched `os.scandir` that returns a context manager whose iterator counts the entries it gives. With a small budget, for example by monkeypatching `_ROLLOUT_MAX_ENTRIES`, the total entries given must not exceed the budget, and the hook returns `{}`. Then change `_numeric_folders` and `_find_rollout` to check the remaining budget before they take the next entry from the iterator.

## Done When
- The Agy test fails if the `result` handler keeps the step totals.
- A mid-stream parser error followed by a hook exception reports both error texts, parser error first.
- The rollout search never takes more entries from `os.scandir` iterators than the budget.
- Run from `/home/ngosi/projects/coding-agent-cli`, once each:
  - `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py tests/test_driver_base.py tests/test_codex_driver.py`
- For final verification, run only the commands listed above. The Coordinator runs the other phase `Verification Checks`.

## Rules
Read and follow these bundled contracts:
- Contract: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/worker-contract.md`
- Response: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/erp.md`
- Notes: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/notes-template.md`
- Journal: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/journal-template.md`

Role boundary: You are the phase implementer, not Coordinator. Edit code only in `/home/ngosi/projects/coding-agent-cli`. Write phase records only under `/home/ngosi/projects/coding-agent-cli`. Leave Coordinator skills and Refract job submission to the Coordinator.

## Response Format
Append the complete `# EXTERNAL RESPONSE` block to `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-04/journal.md`, then return that block and the matching status line from `erp.md`.
