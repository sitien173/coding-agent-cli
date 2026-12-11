# Phase 1: Agy reports context_used and cache-inclusive input

## Goal & Outcome
- Plan Goal: `Usage.context_used` for Codex and Agy has the same meaning as for Claude, the tokens of the latest model request plus its output, in `UsageUpdated` events and in `Result.usage`. Agy `Usage.input` includes cache reads.
- Phase Outcome: Agy `UsageUpdated` events and `Facts.usage` carry `context_used` from the latest DONE step with a non-zero counter, and `input` includes `cache_read_tokens` in both the step path and the cumulative `result` path.

## Context & Architecture
- Code root: `/home/ngosi/projects/coding-agent-cli` | Records root: `/home/ngosi/projects/coding-agent-cli` | Branch: `main` | Base: `refs/plans/context-used-codex-agy/phase-01/base`
- Prior State: No earlier phase. Baseline at `f2b4f17`: ruff format and check pass, pyright 0 errors, pytest 399 passed, 1 skipped, 4 deselected.
- Code Context:
  - `src/coding_agent_cli/_drivers/agy.py`: `AgyParser.__init__` holds `_seen_usage`, `_input_total`, `_output_total`, `_cache_read_total`, and `_usage`. `_build_usage()` returns `Usage(input=..., output=..., cache_read=...)` or `None` fields when no usage was seen. `_handle_usage(usage, *, cumulative, events)` reads `input_tokens`, `output_tokens`, and `cache_read_tokens` with `as_int`. With `cumulative=True` it replaces the totals, else it adds to them. Then it sets `self._usage = self._build_usage()` and appends `UsageUpdated(usage=self._usage)`. `feed_json` calls it with `cumulative=False` for every `step_update` whose `state` is `DONE`, and with `cumulative=True` for the `result` event. `finish` returns `Facts(usage=self._usage, ...)`.
  - Evidence, `tests/fixtures/recorded/agy/1.5.9/shell.stdout.jsonl`: line 3 step usage `{"input_tokens": 9988, "output_tokens": 35, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 10023}`. Line 13 step usage `{"input_tokens": 2169, "output_tokens": 66, "thinking_tokens": 0, "cache_read_tokens": 7947, "total_tokens": 2235}`. Line 14 result usage `{"input_tokens": 12157, "output_tokens": 101, "thinking_tokens": 0, "cache_read_tokens": 7947, "total_tokens": 12258}`. `total_tokens` equals `input_tokens + output_tokens`, so `input_tokens` does not include cache reads. All Agy fixtures show `thinking_tokens` 0. Some fixtures have usage objects with all counters 0.
  - `src/coding_agent_cli/types.py` `Usage` docstring: "Unknown values are ``None``, never zero. ``input`` includes cache reads and writes once."
  - Reference for the meaning: `src/coding_agent_cli/_drivers/claude.py:186` sets `_latest_context_used = base_input + cache_write + cache_read + output` for the latest request.
  - Tests: `tests/test_agy_driver.py` `test_parser_structured_status_and_usage` near line 424 and `test_replay_recorded_nonzero_cache_usage` near line 529 assert the current values. `tests/replay.py` `replay(parser, cli, version, scenario)` returns `(events, result)`.
- Interfaces: none

## Invariants & Boundaries
- Preserve: launch, session, tool, message, text, stop reason, and error handling in `agy.py`. `cache_read` and `output` values. `Usage()` with all `None` fields when no usage is seen. One `UsageUpdated` per usage object, as today.
- `context_window` stays `None`. Do not use `thinking_tokens` or `total_tokens`.
- `context_used` never comes from the cumulative `result` usage.
- No runtime dependency. No log of prompts, argv, or environment values.
- Out of Scope: other drivers, `driver.py`, `types.py`, fixtures, `README.md`, `scripts/`, and later phases. Do not run the `agy` binary or `pytest -m live`.

## Files
Allowed production and test paths:
- `src/coding_agent_cli/_drivers/agy.py` (modify: usage handling only)
- `tests/test_agy_driver.py` (modify: usage assertions and new usage tests)

Worker-owned phase records:
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-01/notes.md` (append `## Task <M>` blocks)
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-01/journal.md` (append `# EXTERNAL RESPONSE` under `## Implementation Response`)

Read-only / Forbidden:
- Do not edit `PLAN.md`, `DESIGN.md`, `.handover.md`, `prompt.md`, other phases, dependencies, or secrets.

## Tasks
- task-1: Write failing tests in `tests/test_agy_driver.py`. Update `test_parser_structured_status_and_usage`: for the step usage `{"input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 30}`, the `UsageUpdated` has `input` 130, `output` 20, `cache_read` 30, `context_used` 150, `context_window` None, and `facts.usage.input` is 130. Update `test_replay_recorded_nonzero_cache_usage`: `input` 20104, `output` 101, `cache_read` 7947, `cache_write` None, `context_used` 10182, `context_window` None, and the last `UsageUpdated` equals `Result.usage`. Add a test where a DONE step with all counters 0 follows a non-zero step and `context_used` keeps the earlier value. Add a test where the cumulative `result` usage after steps keeps `context_used` from the last non-zero step and sets `input` to result `input_tokens + cache_read_tokens`. Run them and confirm they fail on the assertions.
- task-2: In `agy.py`, add `self._context_used: int | None = None`. In `_handle_usage`, add `cache_read_tokens` to the input total in both modes. In the step mode, set `self._context_used = (input or 0) + (cache_read or 0) + (output or 0)` when any of these three is above 0. Make `_build_usage` pass `context_used=self._context_used`. Update the evidence comment in `_handle_usage` so it states that `input_tokens` excludes `cache_read_tokens`, with the `shell.stdout.jsonl:13` evidence. Run the tests to GREEN.

## Done When
- Replay of `agy/1.5.9/shell` gives `Result.usage.input == 20104`, `cache_read == 7947`, `output == 101`, `context_used == 10182`, `context_window is None`.
- The last `UsageUpdated` in that replay equals `Result.usage`.
- An all-zero DONE step does not change `context_used`.
- A run with no usage gives `Usage()`.
- Run from `/home/ngosi/projects/coding-agent-cli`, once each:
  - `export VIRTUAL_ENV=; uv run pytest tests/test_agy_driver.py`
- For final verification, run only the commands listed above. The Coordinator runs the other phase `Verification Checks`.

## Rules
Read and follow these bundled contracts:
- Contract: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/worker-contract.md`
- Response: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/erp.md`
- Notes: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/notes-template.md`
- Journal: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/journal-template.md`

Role boundary: You are the phase implementer, not Coordinator. Edit code only in `/home/ngosi/projects/coding-agent-cli`. Write phase records only under `/home/ngosi/projects/coding-agent-cli`. Leave Coordinator skills and Refract job submission to the Coordinator.

## Response Format
Append the complete `# EXTERNAL RESPONSE` block to `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-01/journal.md`, then return that block and the matching status line from `erp.md`.
