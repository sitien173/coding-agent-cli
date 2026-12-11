# Phase 5: Live Codex evidence, fixtures, and docs

## Goal & Outcome
- Plan Goal: `Usage.context_used` for Codex and Agy has the same meaning as for Claude, the tokens of the latest model request plus its output, in `UsageUpdated` events and in `Result.usage`.
- Phase Outcome: Recorded codex-cli 0.173.0 fixtures, including a reduced rollout file per scenario, prove the Codex context values through replay, and the docs describe the new behavior.

## Context & Architecture
- Code root: `/home/ngosi/projects/coding-agent-cli` | Records root: `/home/ngosi/projects/coding-agent-cli` | Branch: `main` | Base: `refs/plans/context-used-codex-agy/phase-05/base`
- Prior State: Phases 1 to 4 are done. `CodexDriver._post_exit_read_back(req, session_id)` in `src/coding_agent_cli/_drivers/codex.py` finds `$CODEX_HOME/sessions/YYYY/MM/DD/rollout-*-<id>.jsonl` (home from `req.env`, then `os.environ`, then `Path.home() / ".codex"`, relative paths from `req.cwd`) and returns `{path: bytes}` or `{}`. `_CodexParser.finish(read_back)` reads the last valid `token_count` and sets `context_used = input + output - reasoning` and `context_window = model_context_window`. Full suite: 515 passed, 1 skipped, 4 deselected. The user approved live Codex recording on 2026-12-11. Installed: `codex-cli 0.173.0`.
- Code Context:
  - `scripts/record_fixtures.py`: `record_cli(cli, scenarios=None, *, timeout_s=DEFAULT_TIMEOUT_S)` records every scenario of `_scenario_specs(cli)`; for codex: `plain`, `shell`, `edit`, `reasoning`, `invalid_model`, `auth_failure`, `cancel`, `resume`. `_build_codex_call(scenario, prompt, session_id, empty_cfg)` returns `(argv, stdin_text, env)`; `env` sets `CODEX_HOME` to an empty folder only for `auth_failure`, else `None`. Each scenario runs in a throwaway repo `repo` (`resume` reuses the `plain` repo). `_extract_session_id("codex", stdout_text)` returns the `thread.started` `thread_id`. After all captures, `record_cli` builds `scrubber = Scrubber(cwds=cwds, extra_literals=extra_literals)` and writes `<scenario>.stdout.jsonl` (through `scrubber.scrub_jsonl_line`), `<scenario>.stderr.txt`, and `<scenario>.meta.json` to `tests/fixtures/recorded/codex/<version>/`. `raw_root` and `work_root` are deleted in a `finally` block.
  - `scripts/scrub_fixtures.py`: `Scrubber.map_id(raw_id)` maps an id to a stable placeholder, `00000000-0000-4000-8000-<counter>` for UUIDs, keyed by the raw id. `_is_secret_key` treats a key that contains "token" and does not end with "tokens" as secret, so `last_token_usage` and `total_token_usage` would be destroyed by `scrub_value`.
  - `tests/replay.py`: `replay(parser, cli, version, scenario, *, root=FIXTURES, text_delta_limit=None)` calls `parser.finish(read_back)` with an empty dict today.
  - `tests/test_codex_driver.py` `test_recorded_codex_replay_and_truncation(tmp_path, scenario)` hard-codes version `"0.169.0"` and is parametrized over the 0.169.0 scenarios.
  - `tests/test_usage_reconcile.py` `_SETS` lists `("codex", "0.169.0", CodexDriver)` and the other drivers. `test_all_recorded_sets_are_discovered` checks the cli names.
  - `tests/test_fixture_privacy.py` scans every file under `tests/fixtures/recorded/` except `FINDINGS.md`. `tests/test_record_fixtures.py` `test_committed_meta_json_matches_derived_outcome_code` checks every committed meta file.
  - `tests/fixtures/recorded/FINDINGS.md` has a "CLI Versions Recorded" table with `| \`codex\` | \`0.169.0\` | \`codex-cli 0.169.0\` |` and a "### \`codex\` (\`0.169.0\`)" section.
  - `README.md` line 238 reads: "- **Removed behavior:** codex rollout-file parsing is removed; Codex output is parsed from its structured stream." `tests/test_readme.py` asserts that the README does not contain the string `codex_rollout`.
  - `docs/plans/coding-agent-cli-v2/DESIGN.md` line 76 reads: "- Codex rollout file reading. `codex_rollout.py` is deleted."
- Interfaces:
  - Creates: `tests/replay.py`: `replay(parser: Parser, cli: str, version: str, scenario: str, *, root: Path = FIXTURES, text_delta_limit: int | None = None, read_back: Mapping[Path, bytes] | None = None) -> tuple[tuple[Event, ...], Result]`
  - Uses: `CodexDriver._post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]` from Phase 2 and Phase 3.

## Invariants & Boundaries
- Preserve: all drivers, `driver.py`, and the `codex/0.169.0` fixtures. Change a driver only under the stop rule, and then do not change it: stop instead.
- The reduced rollout file has only a `session_meta` line `{"type": "session_meta", "payload": {"id": <mapped id>}}` and `token_count` lines `{"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {...}, "total_token_usage": {...}, "model_context_window": <int>}}}`, with integer values only. It has no prompt, instruction, path, or message text. Build these lines from integers and `Scrubber.map_id`. Do not pass them through `Scrubber.scrub_value` or `scrub_jsonl_line`.
- Reuse `CodexDriver()._post_exit_read_back(Request(driver="codex", prompt="", cwd=repo, env=env or {}), thread_id)` to find and read the real rollout file after each scenario, so the recording uses the same lookup as the library. Read it right after the scenario process exits.
- Never print or log prompts, argv, environment values, or rollout content. Never copy a raw rollout file into the repository.
- Do not run `pytest -m live`. Do not edit `CHANGELOG.md`.
- Stop rule: if a recorded scenario that completed a turn has no `token_count` in its rollout after the run ends, or a replay gives a context value different from the last `token_count` line of its reduced file, stop with `NEXT: BLOCKED` and report the evidence. Do not edit docs in that case.
- If running `codex` fails for an environment reason, such as no network or a sandbox, stop with `NEXT: BLOCKED` and report the error text, with no secrets.

## Files
Allowed production and test paths:
- `scripts/record_fixtures.py` (modify: reduced rollout capture for codex)
- `tests/test_record_fixtures.py` (modify: unit tests for the reduction)
- `tests/replay.py` (modify: `read_back` keyword)
- `tests/fixtures/recorded/codex/0.173.0/*` (create: every default codex scenario, plus `<scenario>.rollout.jsonl` where a rollout exists)
- `tests/test_codex_driver.py` (modify: replay over 0.173.0 and rollout replay test)
- `tests/test_usage_reconcile.py` (modify: add `codex/0.173.0`)
- `tests/fixtures/recorded/FINDINGS.md` (modify)
- `README.md` (modify: the "Removed behavior" bullet and the `context_used` meaning)
- `docs/plans/coding-agent-cli-v2/DESIGN.md` (modify: line 76 only)

Worker-owned phase records:
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-05/notes.md` (append `## Task <M>` blocks)
- `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-05/journal.md` (append `# EXTERNAL RESPONSE` under `## Implementation Response`)

Read-only / Forbidden:
- Do not edit `docs/plans/context-used-codex-agy/PLAN.md`, `DESIGN.md`, `.handover.md`, `prompt.md`, other phases, dependencies, or secrets. Do not read or copy files under `~/.codex` except through `CodexDriver()._post_exit_read_back` in the recorder.

## Tasks
- task-1: In `scripts/record_fixtures.py`, add a pure function that turns rollout bytes and a `Scrubber` into the reduced JSONL text described above, and wire it into `record_cli` for `cli == "codex"`: after each capture, get the `thread_id` from that capture's stdout, read the rollout bytes through `CodexDriver()._post_exit_read_back`, keep them in memory, and write `<scenario>.rollout.jsonl` next to the other fixture files after the stdout of the same scenario is scrubbed. Write unit tests first in `tests/test_record_fixtures.py`: the id is mapped with the same `Scrubber` as the stdout `thread_id`; only the allowed keys survive; string values, instructions, and non-integer counters are dropped; a `token_count` with `info: null` is dropped; no rollout gives no file.
- task-2: Run `export VIRTUAL_ENV=; uv run python scripts/record_fixtures.py --cli codex` once. Confirm that `tests/fixtures/recorded/codex/0.173.0/` exists with every default scenario, then run `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py`. Apply the stop rule.
- task-3: Add the `read_back` keyword to `tests.replay.replay` and pass it to `finish`. Parametrize `test_recorded_codex_replay_and_truncation` over both versions and their scenarios. Add a replay test that passes each `codex/0.173.0/<scenario>.rollout.jsonl` as read-back bytes, under a `Path` whose name ends with `-<mapped id>.jsonl`, and asserts `context_used` and `context_window` against the last `token_count` line of that file. Add `("codex", "0.173.0", CodexDriver)` to `_SETS` in `tests/test_usage_reconcile.py`.
- task-4: Update docs. In `FINDINGS.md`, add the codex-cli 0.173.0 row and a short section on the reduced rollout fixture and the `token_count` shape. In `README.md`, replace the "Removed behavior" bullet with a sentence that says Codex reads only the last `token_count` from its rollout file after the process exits, and add where `Usage` is described that `context_used` is the latest model request plus its output and `context_window` is `None` when unknown. Do not write the string `codex_rollout`. In `docs/plans/coding-agent-cli-v2/DESIGN.md` line 76, add that the non-goal is superseded by `docs/plans/context-used-codex-agy/DESIGN.md`. Run `uv run ruff format` after editing README, because ruff formats Python blocks in Markdown.

## Done When
- `tests/fixtures/recorded/codex/0.173.0/plain.rollout.jsonl` exists, and its `session_meta` id equals the `thread_id` in `plain.stdout.jsonl`.
- Replay of each scenario that has a rollout file gives a non-`None` `context_used` equal to the formula on its last `token_count` line.
- `tests/test_fixture_privacy.py` passes over the new files.
- `tests/test_readme.py` passes.
- Run from `/home/ngosi/projects/coding-agent-cli`, once each:
  - `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py tests/test_codex_driver.py tests/test_usage_reconcile.py tests/test_fixture_privacy.py tests/test_readme.py`
- For final verification, run only the commands listed above. The Coordinator runs the other phase `Verification Checks`.

## Rules
Read and follow these bundled contracts:
- Contract: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/worker-contract.md`
- Response: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/erp.md`
- Notes: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/notes-template.md`
- Journal: `/home/ngosi/.claude/plugins/cache/refract/refract/4.1.9/shared/journal-template.md`

Role boundary: You are the phase implementer, not Coordinator. Edit code only in `/home/ngosi/projects/coding-agent-cli`. Write phase records only under `/home/ngosi/projects/coding-agent-cli`. Leave Coordinator skills and Refract job submission to the Coordinator.

## Response Format
Append the complete `# EXTERNAL RESPONSE` block to `/home/ngosi/projects/coding-agent-cli/docs/plans/context-used-codex-agy/phase-05/journal.md`, then return that block and the matching status line from `erp.md`.
