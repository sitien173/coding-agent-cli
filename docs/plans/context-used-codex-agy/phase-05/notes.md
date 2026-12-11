# Phase 5 Decision Notes

<!-- Created by the worker per worker-contract.md. Append one `## Task <M>` block per task. -->

## Task 1

### Decisions made
- Added `reduce_rollout(data, scrubber) -> str | None` to `scripts/record_fixtures.py`. It rebuilds each line from integers and `Scrubber.map_id`. It keeps the counter keys `input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens`, `reasoning_output_tokens`, `total_tokens` and an integer `model_context_window`.
- A `token_count` line is kept only when `info.last_token_usage` has at least one allowed integer counter. `total_token_usage` is kept as an object, empty when absent.
- `record_cli` reads the rollout for codex right after each scenario process exits, through `CodexDriver()._post_exit_read_back`. It holds the bytes in memory in `rollouts` and writes `<scenario>.rollout.jsonl` after the stdout of the same scenario is scrubbed.
- Imports `CodexDriver` and `Request` at the top of the script, after the `sys.path` setup.

### Spec deviations
- none

### Tradeoffs accepted
- A rollout with a session id but no usable `token_count` gives no file, the same as no rollout.

### Assumptions
- Allowed counter keys follow the keys that the driver and its tests use.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -k reduce_rollout -q` (inert scaffold returning `None`) -> `assert text is not None` failed in 5 tests: `test_reduce_rollout_maps_session_id_like_stdout_thread_id`, `test_reduce_rollout_keeps_only_allowed_keys_and_integers`, `test_reduce_rollout_drops_non_integer_window`, `test_reduce_rollout_drops_null_info_and_keeps_order`, `test_reduce_rollout_skips_malformed_lines`. Result: `5 failed, 4 passed, 23 deselected`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -q` -> `32 passed`. `uv run ruff check` and `uv run pyright` on the two files report no errors.
- Root cause (bugfix only): none

## Task 2

### Decisions made
- Ran `export VIRTUAL_ENV=; uv run python scripts/record_fixtures.py --cli codex` once. Output: `Recorded codex -> tests/fixtures/recorded/codex/0.173.0 (69.4s)`.
- The directory has all 8 default scenarios: `plain`, `shell`, `edit`, `reasoning`, `invalid_model`, `auth_failure`, `cancel`, `resume`.
- Rollout files exist for `plain` (2 lines), `shell` (3), `edit` (4), `reasoning` (2), `resume` (3). Each line count is 1 `session_meta` line plus the `token_count` lines.
- Stop rule check: the 5 scenarios with one `turn.completed` in stdout all have a rollout with a `token_count`. `invalid_model`, `auth_failure`, and `cancel` have no `turn.completed` and no rollout file.
- `plain.rollout.jsonl` `session_meta` id and `plain.stdout.jsonl` `thread_id` are both `00000000-0000-4000-8000-000000000001`. `resume` uses the same thread id.
- Meta outcomes: 5 `success`, `invalid_model` is `request_fatal/invalid_model`, `auth_failure` is `agent_fatal/auth`, `cancel` is `cancelled`.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- A scenario that does not complete a turn needs no rollout under the stop rule.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `ls tests/fixtures/recorded/codex/` -> only `0.169.0` before the recording. No 0.173.0 fixture existed.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py -q` -> `39 passed`.
- Root cause (bugfix only): none

## Task 3

### Decisions made
- `tests/replay.py`: `replay` takes `read_back: Mapping[Path, bytes] | None = None` and passes `read_back or {}` to `parser.finish`. The local empty `read_back` dict is removed because the parameter replaces it.
- `test_recorded_codex_replay_and_truncation` is parametrized over `("0.169.0", "0.173.0")` and the scenarios of each version.
- New `test_recorded_codex_rollout_gives_context_used` runs per `codex/0.173.0/<scenario>.rollout.jsonl`. It builds a `Path` named `rollout-2026-12-11T00-00-00-<mapped id>.jsonl`, and compares `context_used` and `context_window` with the last `token_count` line. It also asserts `context_used is None` without read-back.
- New `test_recorded_rollout_scenarios_include_plain` guards against an empty parametrization.
- `("codex", "0.173.0", CodexDriver)` added to `_SETS` in `tests/test_usage_reconcile.py`.

### Spec deviations
- none

### Tradeoffs accepted
- Duplicate pytest ids `codex-<scenario>` for the two codex versions in `test_usage_reconcile.py` are numbered by pytest. I left the id format unchanged to keep the diff small.

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -k rollout -q` (replay accepted `read_back` but passed `{}`) -> `assert None == 17663` in `test_recorded_codex_rollout_gives_context_used[edit]`, and the same failure for `plain`, `reasoning`, `resume`, `shell`. Result: `5 failed, 12 passed, 109 deselected`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py tests/test_usage_reconcile.py -q` -> `172 passed`. `uv run ruff check` and `uv run pyright` report no errors.
- Root cause (bugfix only): none

## Task 4

### Decisions made
- `FINDINGS.md`: added the `codex` `0.173.0` row and a "`codex` (`0.173.0`) reduced rollout fixture" section before the `pi` section. The section lists the scenarios with a rollout, the line shapes, the counter keys, and the context formula with a worked value from `shell.rollout.jsonl`.
- `README.md`: added a paragraph after the `Result` paragraph that defines `Usage.context_used` and `Usage.context_window`. Replaced the "Removed behavior" bullet with a "Codex rollout file" bullet. The string `codex_rollout` is not in the README (`grep -c codex_rollout README.md` -> `0`).
- `docs/plans/coding-agent-cli-v2/DESIGN.md` line 76: added the supersede sentence. No other line changed.
- `uv run ruff format` ran after the README edit and left 135 files unchanged.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- The "where `Usage` is described" place in the README is the `Result` paragraph, because the README has no separate `Usage` section.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `grep -c '0.173.0' tests/fixtures/recorded/FINDINGS.md` -> `0` before the edit. The row and section did not exist. The docs have no behavioral test beyond `tests/test_readme.py` and `tests/test_fixture_privacy.py`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py tests/test_codex_driver.py tests/test_usage_reconcile.py tests/test_fixture_privacy.py tests/test_readme.py` -> `213 passed`. `uv run pyright` -> `0 errors`.
- Root cause (bugfix only): none

## FIX batch 1

Scope: accepted review findings 1 to 4. Affected checks only.

### Task F1: Ray IDs and request IDs (blocking, privacy)

#### Decisions made
- Shapes found in all committed fixtures of all 4 CLIs: only `codex/0.169.0/auth_failure.stdout.jsonl` and `codex/0.173.0/auth_failure.stdout.jsonl` hold them. Each has 12 lines with `cf-ray: <16 hex>-<3 upper>` and 6 of those lines with `request id: req_<32 hex>`. The `claude`, `pi`, and `agy` fixtures hold none. `"request_id": "id-NNNN"` values are mapped ids and stay.
- `scripts/scrub_fixtures.py`: `Scrubber.scrub_text` now applies 4 rules before the email and UUID rules: labeled `cf-ray` value to `<REDACTED_RAY>`, bare `<16 hex>-<3 upper>` to `<REDACTED_RAY>`, labeled `request id`, `request_id`, or `request-id` value of 16 or more characters to `<REDACTED_REQUEST_ID>`, and bare `req_<16 or more alphanumerics>` to `<REDACTED_REQUEST_ID>`. The labels stay, for example `cf-ray: <REDACTED_RAY>`.
- `tests/test_fixture_privacy.py`: `NETWORK_ID_LEAK_PATTERNS` are checked by `_check_text_for_leaks`, so `test_committed_recorded_fixtures_have_no_privacy_leaks` fails on a raw Ray ID or request ID in any committed file except `FINDINGS.md`.
- One-off pass: ran the 4 scrubber regexes in memory over every file under `tests/fixtures/recorded/` except `FINDINGS.md`. It wrote only the 2 files that changed. Each file changed 12 lines. `git show HEAD:<file>` piped through a value-only `sed` substitution is `cmp`-identical to the new file for both files. No `.meta.json` file changed.

#### Spec deviations
- none

#### Tradeoffs accepted
- Labeled request IDs shorter than 16 characters are not redacted. This keeps mapped ids such as `id-0018` intact.

#### Assumptions
- A request ID in a provider message has a label or the `req_` prefix. Other bare shapes are not known from the committed fixtures.

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py -q` before the scrubber change -> `8 failed, 8 passed`. Failures: `test_scrubber_redacts_cloudflare_ray_and_provider_request_ids_in_text`, `test_scrubber_redacts_ray_and_request_ids_inside_json_strings`, 5 cases of `test_scrubber_redacts_other_ray_and_request_id_shapes`, and `test_committed_recorded_fixtures_have_no_privacy_leaks`. Example assertion: `'failed req_011CVabcdefghijklmnop done' == 'failed <REDACTED_REQUEST_ID> done'` failed.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py -q` after the scrubber change and the fixture pass -> `16 passed`.
- Root cause (bugfix only): the scrubber had no rule for Ray IDs or request IDs in free text. `scrub_value` only mapped values under id keys such as `request_id`. The values sat inside provider error strings.

### Task F2: reducer follows driver rules (blocking)

#### Decisions made
- `reduce_rollout(data, scrubber, *, session_id=None)` now splits on `"\n"` and drops the last element, so an unterminated last line is ignored. Line 1 must be a `session_meta` with a string id, and with `session_id` it must match, case-insensitive. A `token_count` line is kept only when `last_token_usage` has integer `input_tokens`, `output_tokens`, and `reasoning_output_tokens` and the context is not negative. The window uses the driver's `as_int` and is kept when greater than 0.
- Reuses `_json_object`, `_context_from_rollout`, and `as_int` from the driver modules.
- New `checked_rollout(data, session_id, scrubber)` raises `ValueError` when there is no usable context or when `_context_from_rollout` on the reduced bytes, with the mapped id, differs from `_context_from_rollout` on the source bytes.

#### Spec deviations
- none

#### Tradeoffs accepted
- The window rule now follows the driver: a numeric string window is kept as an integer. The earlier test that dropped a string window changed to `test_reduce_rollout_window_follows_driver_rule`.

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -q` with the old reducer -> failures such as `assert 3 == 2` (token_count without a required counter kept, 3 cases), `assert '<reduced text>' is None` (3 cases: session_meta not first, session id mismatch, unterminated only line), `assert (11, None) == (11, 1000)` (parity), `Failed: DID NOT RAISE ValueError` (`test_checked_rollout_raises_without_usable_context`).
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py tests/test_fixture_privacy.py -q` -> `75 passed`.
- Root cause (bugfix only): the old reducer used `splitlines()` and a loose per-line filter, not the driver's line rules.

### Task F3: recorder rollout gate and stale file (blocking)

#### Decisions made
- `record_cli` now plans all writes in memory: scrubbed stdout, checked rollout, stderr, and meta, in the same order as before so mapped ids stay stable. For codex, a scenario whose raw stdout has a `turn.completed` line must have a rollout that passes `checked_rollout`. Otherwise it raises `RuntimeError("codex scenario '<scenario>' completed a turn but has no usable rollout")`. The message holds only the scenario name.
- After the check passes, it creates the output folder, removes `<scenario>.rollout.jsonl` for each scenario with no usable rollout, and writes the planned files.
- `tests/test_codex_driver.py`: `_completed_turn_scenarios()` reads the 0.173.0 stdout files and returns scenarios with `turn.completed`. The parametrized test asserts the rollout file exists, then checks the context values.
- Tests with fakes in `tests/test_record_fixtures.py` patch `_run_capture`, `_get_cli_version`, `_make_throwaway_repo`, `CodexDriver`, and `RECORDED_ROOT`. No coding-agent binary ran. The recording script did not run.

#### Spec deviations
- none

#### Tradeoffs accepted
- A rollout that exists but fails the check for a scenario with no `turn.completed` gives no file and removes the old one. It does not raise.

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -q` with the old `record_cli` -> `Failed: DID NOT RAISE RuntimeError` (5 cases), `assert not out_dir.exists()` failed, and the stale `invalid_model.rollout.jsonl` still existed.
  - RED (replay discovery): with `shell.rollout.jsonl` moved away temporarily, `uv run pytest tests/test_codex_driver.py -k rollout -q` -> `shell completed a turn but has no rollout fixture`, `1 failed, 16 passed`. The file was restored and `git status` shows no change to it.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py tests/test_fixture_privacy.py -q` -> `75 passed`. `uv run pytest tests/test_codex_driver.py -k rollout -q` -> `17 passed`.
- Root cause (bugfix only): `record_cli` wrote stdout before the rollout step and skipped a missing rollout without a check. It never removed an old sidecar.

### Task F4: README wording (non-blocking)

#### Decisions made
- `README.md`: the "Codex rollout file" bullet now says the driver uses the last valid `token_count`. `grep -c codex_rollout README.md` -> `0`. `uv run ruff format` ran after the edit.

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
  - RED: `grep -c 'last valid' README.md` -> `0` before the edit. No test covers this wording.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_readme.py` is part of the combined run below -> passed.
- Root cause (bugfix only): none

### Batch checks
- `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py tests/test_codex_driver.py tests/test_readme.py tests/test_usage_reconcile.py` -> `249 passed`.
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix && uv run pyright` -> `135 files left unchanged`, `All checks passed!`, `0 errors, 0 warnings, 0 informations`.

## FIX batch 2

Scope: accepted review findings 1 to 4. Affected checks only. No fixture file changed.

### Task G1: synthetic IDs in test code (blocking, privacy)

#### Decisions made
- `tests/test_fixture_privacy.py`: `_RAW_RAY` is now `0123456789abcdef-XYZ` and `_RAW_REQUEST_ID` is now `req_0123456789abcdef0123456789abcdef`. The two inline Ray values in the shape tests are now synthetic too.
- Leak check: collected the 34 distinct Ray and request ID values removed by `git diff 1b62093 b2bed16 -- tests/fixtures/recorded` into a temporary file in `/tmp`, searched the working tree with `grep -rlF -f`, and deleted the temporary file. No value is printed in this record.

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
  - RED: the `grep -rlF` search found removed values in 1 file, `tests/test_fixture_privacy.py`, on 3 lines.
  - GREEN: the same search after the edit found 0 files. `uv run pytest tests/test_fixture_privacy.py` passes.
- Root cause (bugfix only): batch 1 copied real values into the unit tests as inputs.

### Task G2: header values in JSON form (blocking)

#### Decisions made
- `scripts/scrub_fixtures.py`: `RAY_LABELED_RE` and `REQUEST_ID_LABELED_RE` accept an optional quote, plain or backslash-escaped, after the name and before the value. This covers `"cf-ray": "<value>"`, `\"cf-ray\": \"<value>\"`, and single-quoted forms. A Ray value of 16 hex characters needs no location suffix. The request ID rule skips `<REDACTED_REQUEST_ID>` and the mapped placeholder prefix `00000000-0000-4000-8000-`.
- `Scrubber.scrub_value` redacts a string under the key `cf-ray` or `x-request-id`, case-insensitive, to `<REDACTED_RAY>` or `<REDACTED_REQUEST_ID>`. This covers parsed header objects.
- `NETWORK_ID_LEAK_PATTERNS` in `tests/test_fixture_privacy.py` use the same optional quote rule, so the gate finds the same forms.
- Existing redactions are unchanged. `git status --short tests/fixtures` shows no change, and `test_committed_recorded_fixtures_have_no_privacy_leaks` passes.

#### Spec deviations
- none

#### Tradeoffs accepted
- A labeled request ID shorter than 16 characters, such as `id-0018`, is not redacted. This keeps mapped ids.

#### Assumptions
- Header names are `cf-ray` and `x-request-id`, matched without regard to case.

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py -q` before the scrubber and gate change -> `21 failed, 24 passed`. The failures cover plain JSON, escaped JSON, and single-quoted forms for `cf-ray` and `x-request-id`, in `scrub_text`, in `scrub_value` and `scrub_jsonl_line`, and in the gate.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py -q` -> `45 passed`.
- Root cause (bugfix only): the labeled rules required the separator right after the name, so a closing quote before the colon broke the match, and `scrub_value` had no rule by header key.

### Task G3: mismatch is not missing evidence (blocking)

#### Decisions made
- `scripts/record_fixtures.py`: new `NoRolloutEvidence(ValueError)` and `RolloutMismatch(ValueError)`. `checked_rollout` raises `NoRolloutEvidence` when the source or reduced rollout has no usable context, and `RolloutMismatch` when the contexts differ.
- `record_cli` replaces `contextlib.suppress(ValueError)`. `NoRolloutEvidence` gives no sidecar, and a scenario with `turn.completed` still raises. `RolloutMismatch` raises `RuntimeError("codex scenario '<scenario>' rollout context differs from its reduced context")` for every codex scenario. The check runs in the planning phase, so no file is written or deleted before it.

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
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -q` with the exception classes present but unused -> `test_record_cli_mismatch_raises_for_every_scenario_and_touches_no_file[stdout1]` failed with `DID NOT RAISE RuntimeError`, and `test_checked_rollout_distinguishes_missing_evidence_from_mismatch` failed with `ValueError: rollout has no usable token_count`. Result: `2 failed, 61 passed`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -q` -> `63 passed`. The mismatch tests check that the old stdout and the old rollout sidecar are unchanged, and that the error text holds the scenario name and no thread id.
- Root cause (bugfix only): `contextlib.suppress(ValueError)` caught the mismatch error, so a scenario without `turn.completed` lost its old sidecar.

### Task G4: replay union (non-blocking)

#### Decisions made
- `tests/test_codex_driver.py`: `_rollout_replay_scenarios(directory)` returns the union of completed-turn scenarios and every scenario with a `*.rollout.jsonl` file. The replay test still asserts that the rollout file exists, so a completed-turn scenario without a sidecar fails.
- `_completed_turn_scenarios` takes an optional directory so a unit test can use a temporary folder.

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
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -k rollout_replay_scenarios -q` with the helper returning completed scenarios only -> `assert ['a', 'b'] == ['a', 'b', 'c']`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -k rollout -q` -> `18 passed, 109 deselected`.
- Root cause (bugfix only): none

### Batch checks
- `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py tests/test_codex_driver.py` -> `235 passed`.
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix && uv run pyright` -> `135 files left unchanged`, `All checks passed!`, `0 errors, 0 warnings, 0 informations`.

## FIX batch 3

Scope: accepted review findings 1 and 2. Affected checks only. No fixture file changed. No real Ray ID or request ID is printed here.

### Task H1: short labeled request IDs (blocking)

#### Decisions made
- `scripts/scrub_fixtures.py` `REQUEST_ID_LABELED_RE` now matches any nonempty value after a `request id`, `request_id`, or `request-id` label, with the value running to the next whitespace, quote, backslash, comma, semicolon, `)`, `}` or `]`. The optional quote rules for plain, single-quoted, and escaped JSON stay.
- Exclusions kept: `<REDACTED_REQUEST_ID>` and the prefix `00000000-0000-4000-8000-`. Two exclusions are new, because committed fixtures hold them: the mapped id form `id-NNNN` (for example the `request_id` values in the `claude` fixtures) and the JSON literals `null`, `true`, and `false`.
- `NETWORK_ID_LEAK_PATTERNS` in `tests/test_fixture_privacy.py` uses the same value rule and the same exclusions.
- `git status --short tests/fixtures` shows no change, and `test_committed_recorded_fixtures_have_no_privacy_leaks` passes.

#### Spec deviations
- The finding names two exclusions. I added `id-NNNN` and `null`, `true`, `false` as a third and fourth, because the committed fixtures need them to pass the gate without a byte change.

#### Tradeoffs accepted
- A value after a request ID label that has the form `id-NNNN` is kept, so a real value of that exact form would pass. The scrubber produces this form as its own placeholder.

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py -q` after adding the tests -> `37 failed, 50 passed`. They are 18 scrubber cases and 18 gate cases for values `abc123`, `a`, `x9` in 6 forms (text with colon, text with equals, plain JSON for `x-request-id`, plain JSON for `request_id`, escaped JSON, single-quoted), and 1 case from my own test that assumed `scrub_text` keeps a placeholder UUID unchanged. The latter assumption is wrong because `scrub_text` maps every UUID. I moved that case to a gate-only test. I also fixed a template brace error in the expected strings of my tests.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py` -> `153 passed`.
- Root cause (bugfix only): the value rule required 16 or more characters.

### Task H2: reduction None with a source context is a mismatch (blocking)

#### Decisions made
- `checked_rollout` reads the source context first. It raises `NoRolloutEvidence` only when the source context is `None`. It raises `RolloutMismatch` when the source has a context and `reduce_rollout` returns `None` or the reduced context differs.
- `record_cli` is unchanged. It already turns `RolloutMismatch` into a `RuntimeError` that names only the scenario, before any write or delete.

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
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_record_fixtures.py -q` -> `scripts.record_fixtures.NoRolloutEvidence: rollout has no usable token_count` in `test_checked_rollout_raises_mismatch_when_source_has_context_but_reduction_is_none`, and `Failed: DID NOT RAISE RuntimeError` in `test_record_cli_reduction_none_with_source_context_raises_and_touches_no_file`. Result: `2 failed, 64 passed`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py` -> `153 passed`. The `record_cli` test checks that the old stdout and the old sidecar are unchanged and no new file exists.
- Root cause (bugfix only): `checked_rollout` tested `reduced is None or expected is None` together, so a reduction failure looked like missing evidence.

### Batch checks
- `export VIRTUAL_ENV=; uv run pytest tests/test_fixture_privacy.py tests/test_record_fixtures.py` -> `153 passed`.
- `export VIRTUAL_ENV=; uv run ruff format && uv run ruff check --fix && uv run pyright` -> `135 files left unchanged`, `All checks passed!`, `0 errors, 0 warnings, 0 informations`.
