# Phase 1 Decision Notes

## Task 1

### Decisions made
- Added fixture replay tests for all four built-in drivers and a custom read-back driver.

### Spec deviations
- The initial RED test checked the public signatures. It did not test behavior. Most behavioral tests were added after implementation.

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- Decide whether the missing behavioral RED evidence blocks acceptance.

### Test evidence
- RED: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `1 failed in 0.05s`, because `executor` was absent from the `run` signature. This is not behavioral RED evidence.
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `8 passed in 0.15s`.
- Root cause: none.

## Task 2

### Decisions made
- Reused `TransportOutcome` as the base for `ExecOutcome`.
- Replaced the first launch argument with the exact executor-resolved string.

### Spec deviations
- No behavioral RED run preceded implementation.

### Tradeoffs accepted
- none

### Assumptions
- The executor owns transport supervision and remote cleanup.

### Follow-ups for human
- Review the missing behavioral RED evidence.

### Test evidence
- RED: none. The signature failure under Task 1 was not behavioral.
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `8 passed in 0.15s`.
- Root cause: none.

## Task 3

### Decisions made
- Exported the executor types and documented the custom executor contract.

### Spec deviations
- No RED test preceded the export and documentation changes.

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- Review the missing RED evidence.

### Test evidence
- RED: none.
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py tests/test_api_contract.py tests/test_readme.py -q` -> `24 passed in 5.43s`.
- Root cause: none.

## Final checks
- `uv run ruff check src/coding_agent_cli/executor.py src/coding_agent_cli/driver.py src/coding_agent_cli/api.py src/coding_agent_cli/__init__.py tests/test_executor.py` -> `All checks passed!`
- `uv run pyright` -> `0 errors, 0 warnings, 0 informations`.
- Full suite and repository-wide format and lint commands were not run. The phase prompt reserves final verification to its listed command.

## Fix 1

### Decisions made
- Validate remote request arguments without checking the local working directory. Use a relative placeholder for check probes.
- Cancel and await lookup tasks before reporting cancellation. Tag caller and parser callback failures separately.
- Preserve wrapper argv and probe versions. Map unknown spawn failure codes to `SPAWN_FAILED`.

### Spec deviations
- none

### Tradeoffs accepted
- `check` leaves probe directory selection to the executor.

### Assumptions
- none

### Follow-ups for human
- none for this fix batch. The original task evidence gaps remain recorded above.

### Test evidence
- RED: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q --tb=no` -> `14 failed, 11 passed in 0.64s`.
  - Finding 1: `test_remote_cwd_and_probe_directory` failed because no executor launch occurred. `test_executor_contract_documentation[terms0]` failed for missing probe documentation.
  - Finding 2: `test_which_exception_is_classified[run]` and `[check]` raised `RuntimeError: lookup exploded`.
  - Finding 3: `test_cancel_during_lookup_waits_for_cleanup` timed out while lookup remained pending.
  - Finding 4: `test_wrapper_argv_is_preserved` failed because the wrapper argument was replaced.
  - Finding 5: `test_spawn_callback_exception_propagates_after_cleanup[False]` and `[True]` did not raise the callback exception.
  - Finding 6: `test_parser_failure_origin[transport]` returned a parser error for an executor exception. The parser-origin control passed.
  - Finding 7: `test_unknown_spawn_failure_code` raised `ValueError: 'alien' is not a valid ErrorCode`. `test_executor_contract_documentation[terms2]` failed for missing code documentation.
  - Finding 8: `test_check_help_failure_preserves_version` returned `version=None`.
  - Finding 9: `test_executor_contract_documentation[terms1]` failed for missing delivery and cleanup requirements.
  - Finding 10: `test_executor_module_exports` failed because `__all__` was absent.
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `25 passed in 0.14s`.
- Final GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py tests/test_driver_base.py tests/test_api_contract.py tests/test_readme.py -q` -> `70 passed in 10.31s`.
- Root cause: local request validation ran before executor selection. The executor branches did not separate lookup, callback, parser, and transport failures or preserve wrapper arguments and partial probe results. The contract documentation and module exports omitted the specified terms.

## Fix 2

### Decisions made
- Check the cancellation event directly after lookup wait and await pending task cleanup.
- Inspect nested exception groups for caller failures first and parser failures second. Classify other groups as spawn failures.
- Compare wrapper arguments with the original launch tuple. Use a Windows-style path in the regression test.
- Preserve falsy spawn callbacks and classify an empty executor spawn failure as `SPAWN_FAILED`.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- The original phase behavioral RED evidence gap and the Agy Windows limitation remain recorded in earlier phase records.

### Test evidence
- RED: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q --tb=no` -> `8 failed, 25 passed in 0.16s`.
  - Finding 1: `test_cancel_after_lookup_before_waiter_runs` returned `MISSING_CLI` instead of `CANCELLED`.
  - Finding 2: `test_task_group_failure_provenance[spawn]`, `[event]`, `[parser]`, and `[mixed]` failed. Executor-only group handling passed.
  - Finding 3: `test_wrapper_argv_is_preserved` compared a Windows-style launch argument with a hard-coded POSIX string.
  - Finding 4: `test_falsy_spawn_callback_is_called` recorded no callback invocation.
  - Finding 5: `test_empty_spawn_failure_is_failure` returned `NO_OUTPUT` instead of `SPAWN_FAILED`.
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `33 passed in 0.18s`.
- Final GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py tests/test_driver_base.py tests/test_api_contract.py tests/test_readme.py -q` -> `78 passed in 10.38s`.
- Root cause: the lookup branch relied on waiter task membership rather than event state. Grouped callback exceptions reached the generic executor exception handler. The wrapper assertion assumed POSIX path syntax, and two conditions used truthiness instead of explicit `None` checks.

## Fix 2 continuation

### Decisions made
- Suppress the intermediate exception group when re-raising `_CallerFailure`. The outer handler still raises the original caller exception.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- Earlier phase debt remains recorded above.

### Test evidence
- Characterization before edit: `export VIRTUAL_ENV=; uv run pytest 'tests/test_executor.py::test_task_group_failure_provenance' -q` -> `5 passed in 0.07s`.
- Lint after edit: `export VIRTUAL_ENV=; uv run ruff check` -> `All checks passed!`
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `33 passed in 0.17s`.
- Root cause: the explicit raise inside an exception handler lacked an explicit cause, which triggered B904.

## Fix 3

### Decisions made
- Preserve caller failure precedence. Classify a group with independent executor failures as `SPAWN_FAILED` before parser-only failures.
- Flatten independent group leaves in their original order. Use the exception type name when a leaf has no message.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- none

### Follow-ups for human
- Earlier phase debt remains recorded above.

### Test evidence
- RED: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q --tb=short` -> `3 failed, 33 passed in 0.31s`.
  - `test_executor_group_reports_independent_leaf_messages[executor]`: diagnostic contained `executor summary (1 sub-exception)` instead of `transport offline`.
  - `test_executor_group_reports_independent_leaf_messages[mixed]`: returned `PARSER_ERROR` instead of `SPAWN_FAILED`.
  - `test_executor_group_reports_independent_leaf_messages[nested]`: diagnostic contained `outer summary (2 sub-exceptions)` instead of `first leaf; second leaf; OSError`.
- GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_executor.py -q` -> `36 passed in 0.15s`.
- Final checks: `uv run ruff format --check` -> `143 files already formatted`; `uv run ruff check` -> `All checks passed!`; `uv run pyright` -> `0 errors, 0 warnings, 0 informations`; `uv run pytest tests/test_executor.py tests/test_driver_base.py -q` -> `65 passed in 5.65s`.
- Root cause: the group handler chose parser classification whenever any parser failure existed and used the exception group summary for other failures.
