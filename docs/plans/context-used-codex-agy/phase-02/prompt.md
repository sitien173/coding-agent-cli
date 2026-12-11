# Phase 2: Base post-exit read-back hook and final UsageUpdated

## Goal & Outcome
- Plan Goal: `Usage.context_used` for Codex and Agy has the same meaning as for Claude, the tokens of the latest model request plus its output, in `UsageUpdated` events and in `Result.usage`.
- Phase Outcome: `CliDriver` has a private post-exit hook through which a driver supplies bytes that it read after the process exits, and `CliDriver.run` sends one final `UsageUpdated` so that the last `UsageUpdated` of a run equals `Result.usage` when usage is known.

## Context & Architecture
- Code root: `/home/ngosi/projects/coding-agent-cli` | Records root: `/home/ngosi/projects/coding-agent-cli` | Branch: `main` | Base: `refs/plans/context-used-codex-agy/phase-02/base`
- Prior State: Phase 1 is done. The Agy parser sets `context_used` and includes cache reads in `input`. Full suite: 403 passed, 1 skipped, 4 deselected.
- Code Context:
  - `src/coding_agent_cli/driver.py`: `CliDriver.run` is `@final`. It creates `tmp`, `read_back: dict[Path, bytes]`, `parser_error`, `open_messages`, and `sequence`. The inner `emit(event)` increments `sequence` and calls `on_event(replace(event, sequence=sequence))`. `deliver(event)` wraps `emit` for parser events. `cleanup()` reads each `launch.read_back` path into `read_back` and then removes `tmp`. It runs as the transport `cleanup_hook` with `cleanup_timeout_s=3.0`. After `outcome = await run_transport(...)` returns, `run` calls `facts = parser.finish(read_back)` in a `try` block that sets `parser_error` on exception. Then it emits `MessageCompleted` for each open message. After the `finally` that removes `tmp`, it builds `RunFacts` and calls `classify`, and `_complete` emits `RunCompleted`. `outcome.spawn_failure` is a non-empty string on spawn failure.
  - `driver.py` already imports `Usage` from `.types` and `Event, MessageCompleted, MessageStarted, RawEvent, RunCompleted, TextDelta` from `.events`. `SessionIdentified` and `UsageUpdated` live in `src/coding_agent_cli/events.py`. `SessionIdentified` has a `session_id: str` field. `UsageUpdated` has a `usage: Usage` field. `Usage` is a frozen dataclass, so `==` compares field values.
  - `tests/test_driver_base.py`: `_Parser` and `_Driver(CliDriver)` test classes, `_setup()` returns a `DriverRegistry` with `"toy"`, `_req(*args, **kwargs)` builds a `Request`. Scripts in `tests/fixtures/fake_cli/` such as `print_then_exit.py` and `exit_now.py` are run with `sys.executable`. Read the existing tests for how they call `run` with a registry and collect events with `on_event`.
  - `tests/replay.py`: `replay(parser, cli, version, scenario)` feeds a recorded fixture to a parser and returns `(events, result)`. `FIXTURES` is the recorded root. Recorded sets: `claude/2.1.296`, `pi/1.5.2`, `agy/1.5.9`, `codex/0.169.0`. Each scenario has a `<scenario>.meta.json`. Read `tests/test_claude_driver.py`, `tests/test_pi_driver.py`, `tests/test_agy_driver.py`, and `tests/test_codex_driver.py` for how each builds its parser for replay. Some parsers take a `Request` or constructor arguments.
- Interfaces:
  - Creates: `src/coding_agent_cli/driver.py`: `CliDriver._post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]`, default returns `{}`.

## Design to implement
1. Add `_post_exit_read_back` to `CliDriver` as a normal method, not abstract, with a one-line docstring that says it runs after the process exits and before `Parser.finish`.
2. In `run()`, `emit` records the `session_id` of the last `SessionIdentified` it sends and the `usage` of the last `UsageUpdated` it sends.
3. After `run_transport` returns, and only when `outcome.spawn_failure` is empty, call `read_back.update(self._post_exit_read_back(req, seen_session_id or req.session_id))` inside the same `try` block as `parser.finish(read_back)`, before `finish`. An exception from the hook sets `parser_error` the same way as an exception from `finish`.
4. After the open messages are closed, send `UsageUpdated(usage=facts.usage)` through `emit` if `parser_error` is `None`, `facts.usage != Usage()`, and `facts.usage != last_usage`. It must come before `RunCompleted`.
5. Do not call the hook inside `cleanup()` or the transport `cleanup_hook`.

## Invariants & Boundaries
- Preserve: `run` stays `@final`. `Launch`, `Parser`, `Facts`, `__all__`, and `README.md` do not change. `tmp` is removed on every path. Event order: parser events, synthesized `MessageCompleted` events, the final `UsageUpdated`, then `RunCompleted`. Sequence numbers stay strictly increasing.
- No runtime dependency. No log of prompts, argv, or environment values.
- Out of Scope: all drivers in `src/coding_agent_cli/_drivers/`, `_transport.py`, `_classify.py`, fixtures, docs, and later phases. Do not run any coding-agent binary or `pytest -m live`.
- Stop rule: if `tests/test_usage_reconcile.py` fails for any recorded scenario, stop with `NEXT: BLOCKED` and report the scenario, the last `UsageUpdated` usage, and `Result.usage`. Do not change a driver to make it pass.

## Files
Allowed production and test paths:
- `src/coding_agent_cli/driver.py` (modify: hook and final `UsageUpdated`)
- `tests/test_driver_base.py` (modify: tests for the hook and the final event)
- `tests/test_usage_reconcile.py` (create: replay check over all recorded fixtures)

Worker-owned phase records:
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-02/notes.md` (append `## Task <M>` blocks)
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-02/journal.md` (append `# EXTERNAL RESPONSE` under `## Implementation Response`)

Read-only / Forbidden:
- Do not edit `PLAN.md`, `DESIGN.md`, `.handover.md`, `prompt.md`, other phases, dependencies, or secrets.

## Tasks
- task-1: Write failing tests in `tests/test_driver_base.py`, using the existing `_Driver` and `_Parser` classes or small subclasses: the hook gets the last `SessionIdentified.session_id`, or `req.session_id` when no `SessionIdentified` was sent; `finish` gets the hook bytes merged with the `Launch.read_back` bytes; the hook is not called after a spawn failure, for example a missing executable path in `Launch.argv`; a hook exception gives a result with a parser error; a final `UsageUpdated` comes after the parser events and before `RunCompleted` when `Facts.usage` differs from the last sent usage; no extra `UsageUpdated` when they are equal; no extra `UsageUpdated` when `Facts.usage == Usage()`; no final `UsageUpdated` when the parser failed. Confirm that they fail on assertions.
- task-2: Create `tests/test_usage_reconcile.py`. Discover every scenario from the `*.meta.json` files of `claude/2.1.296`, `pi/1.5.2`, `agy/1.5.9`, and `codex/0.169.0`. Replay each with `tests.replay.replay` and the driver's parser, built the same way the driver test files build it. Assert that the last `UsageUpdated` usage equals `Result.usage`, or that there is no `UsageUpdated` and `Result.usage == Usage()`. Apply the stop rule.
- task-3: Implement the design in `driver.py`. Run the tests to GREEN.

## Done When
- All new tests pass.
- `tests/test_usage_reconcile.py` passes for every scenario without a change to any driver.
- `git diff refs/plans/context-used-codex-agy/phase-02/base -- README.md src/coding_agent_cli/__init__.py` prints nothing.
- Run from `/home/ngosi/projects/coding-agent-cli`, once each:
  - `export VIRTUAL_ENV=; uv run pytest tests/test_driver_base.py tests/test_usage_reconcile.py`
- For final verification, run only the commands listed above. The Coordinator runs the other phase `Verification Checks`.

## Rules
Read and follow these bundled contracts:
- Contract: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/worker-contract.md`
- Response: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/erp.md`
- Notes: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/notes-template.md`
- Journal: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/journal-template.md`

Role boundary: You are the phase implementer, not Coordinator. Edit code only in `/home/ngosi/projects/coding-agent-cli`. Write phase records only under `/home/ngosi/projects/coding-agent-cli`. Leave Coordinator skills and Refract job submission to the Coordinator.

## Response Format
Append the complete `# EXTERNAL RESPONSE` block to `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-02/journal.md`, then return that block and the matching status line from `erp.md`.
