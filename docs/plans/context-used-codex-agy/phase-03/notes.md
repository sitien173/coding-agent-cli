# Phase 3 Decision Notes

<!-- Created by the worker per worker-contract.md. Append one `## Task <M>` block per task. -->

## Task 1

### Decisions made
- Added the inert scaffold `_CodexParser.__init__(self, *, requested_session=None)` before the RED run, so parser tests fail on assertions and not on a `TypeError`.
- `finish` takes the last line that qualifies. A later `token_count` that has `info: null`, a missing field, or `used < 0` is skipped, and the earlier valid line is used.
- Token fields must be plain integers (not `bool`, not strings). `model_context_window` uses `as_int` as the prompt says.

### Spec deviations
- none

### Tradeoffs accepted
- none

### Assumptions
- The prompt does not say whether the "skip" for `used < 0` falls back to an earlier line. This work assumes it does.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -q -k finish` -> `15 failed, 13 passed, 51 deselected`. First failure: `assert None == 19368` on `usage.context_used` in `test_finish_reads_context_from_last_token_count`. The 13 passes are the negative cases that hold before the change.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -q` -> `99 passed`
- Root cause (bugfix only): none

## Task 2

### Decisions made
- Hook tests isolate the Codex home with `Request.env["CODEX_HOME"]` or with `monkeypatch` of `os.environ` and `Path.home`. No test reads the real `~/.codex`.
- The non-UUID test patches `os.scandir`, `os.listdir`, `os.open`, `os.stat`, `os.lstat`, `os.fstat`, and `Path.home` to raise, then checks the result is `{}`.
- The unreadable-file test uses `chmod(0)` and skips when the process can still read the file.
- The first end-to-end fake script gave `Outcome.RETRYABLE` because it printed no `agent_message`. This was a fixture error, not a behavioral failure. The script now prints one `agent_message`, as the existing end-to-end test does.

### Spec deviations
- none

### Tradeoffs accepted
- Symlink tests skip on Windows.

### Assumptions
- A session id is a UUID only when it is lower-case 8-4-4-4-12 hex (same shape as `_UUID_PATTERN` in `agy.py`). No test covers upper-case ids because the prompt does not define them.

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -q` -> `24 failed, 76 passed` (15 from Task 1, 9 new). The new failures are `test_hook_returns_path_and_bytes` and the 5 other positive hook tests, `test_hook_reads_small_file_in_full`, `test_hook_large_file_returns_first_line_and_line_aligned_tail`, and the end-to-end test. After the script fix: `assert Usage(...) == Usage(...)` with `context_used: None != 19368`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -q` -> `99 passed`
- Root cause (bugfix only): none

## Task 3

### Decisions made
- `CodexDriver._post_exit_read_back` returns `{}` for a missing or non-UUID id before any file system call. It then resolves the home (`req.env`, `os.environ`, `Path.home() / ".codex"`, empty counts as unset), checks `sessions` with `os.lstat`, and searches numeric `YYYY/MM/DD` folders newest first with `os.scandir` and `follow_symlinks=False`.
- The search stops with an `OSError` after 10,000 entries (`_ROLLOUT_MAX_ENTRIES`). The hook turns every `OSError` into `{}`.
- `_read_rollout` opens with `O_RDONLY | O_NOFOLLOW | O_CLOEXEC`, checks `os.fstat`, reads at most 2 MiB in full, or else the first line (at most 64 KiB) and the last 2 MiB with the first partial line dropped. It closes the descriptor in a `finally` block.
- `_CodexParser.finish` picks the entry whose name ends with `-<sid>.jsonl` and sets `context_used` and `context_window` with `dataclasses.replace`. The parser performs no I/O.
- A new `_UUID_RE` and four size constants live in `codex.py`.

### Spec deviations
- none

### Tradeoffs accepted
- When several rollout files of one session exist in one day folder, the hook picks the largest file name (the newest timestamp).

### Assumptions
- none

### Follow-ups for human
- none

### Test evidence
- RED -> GREEN:
  - RED: see Task 1 and Task 2 (24 failures on the unimplemented behavior).
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `99 passed in 0.18s`. Also `uv run ruff format` (no changes), `uv run ruff check --fix` (all checks passed), `uv run pyright` (0 errors) after the change.
- Root cause (bugfix only): none

## FIX batch 1

### Task 1: `O_NONBLOCK` on open

#### Decisions made
- `_read_rollout` adds `getattr(os, "O_NONBLOCK", 0)` to the open flags. The `fstat` regular-file check still runs before any read.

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
  - RED: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py -q` -> `test_read_rollout_opens_without_blocking_on_fifo_paths`: `assert all(flags & os.O_NONBLOCK ...)` gave `assert False`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `109 passed`

### Task 2: large-file boundaries

#### Decisions made
- The header read returns `None` when the first 64 KiB hold no `\n`. No synthetic newline is added.
- The tail read starts one byte early (`size - 2 MiB - 1`) and reads 2 MiB plus 1 byte. The first tail record is dropped only when the byte before the tail offset is not `\n`.
- The exact-offset test builds a padded `token_count` line so that the line starts at the tail offset and fills the tail with one short extra line.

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
  - RED: `test_read_rollout_large_file_without_newline_in_header_gives_none`: `assert b'{"type": "session_meta", ...' is None`. `test_hook_large_file_keeps_first_tail_line_at_exact_offset`: `assert None == 10` on `context_used`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `109 passed`

### Task 3: `RecursionError` in `_json_object`

#### Decisions made
- `_json_object` catches `(ValueError, RecursionError)` and treats the line as unusable.

#### Spec deviations
- The RED failure is an unhandled `RecursionError` from `json.loads` inside `finish`, not an `assert` line. The test calls `finish` and then asserts the value, so the exception is the behavioral failure at the intended place.

#### Tradeoffs accepted
- none

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `test_finish_deeply_nested_line_does_not_hide_earlier_valid_line` -> `RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string`
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `109 passed`

### Task 4: relative `CODEX_HOME`

#### Decisions made
- `_codex_home` returns `home` when it is absolute, else `req.cwd / home`. This applies to `req.env` and to `os.environ`.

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
  - RED: `test_hook_resolves_relative_codex_home_from_request_cwd[request]` and `[process]` -> `assert {} == {PosixPath('.../work/rel_home/sessions/...'): ...}`
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `109 passed`

### Task 5: `Path.home()` failure

#### Decisions made
- The hook resolves the home inside its `try` block and returns `{}` on `OSError`, `RuntimeError`, or `KeyError`.

#### Spec deviations
- The RED failure is the unhandled `RuntimeError` or `KeyError` that the patched `Path.home` raises through the hook, not an `assert` line.

#### Tradeoffs accepted
- none

#### Assumptions
- none

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `test_hook_home_lookup_failure_gives_empty[error0]` -> `RuntimeError: no home`. `[error1]` -> `KeyError: 'HOME'`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `109 passed`

### Task 6: case-insensitive session id

#### Decisions made
- `_UUID_RE` uses `re.IGNORECASE`. The hook passes `session_id.lower()` to the file search. `finish` matches the file name suffix with the lower-case id. The `session_meta` id compare lower-cases both sides. `Facts.session_id` is unchanged.
- This replaces the Task 2 assumption in the first batch that only lower-case ids count.

#### Spec deviations
- none

#### Tradeoffs accepted
- none

#### Assumptions
- Rollout file names on disk use lower-case ids, so the lower-case suffix match is enough.

#### Follow-ups for human
- none

#### Test evidence
- RED -> GREEN:
  - RED: `test_hook_uppercase_session_id_finds_lowercase_rollout` -> `assert {} == {PosixPath('.../rollout-...'): ...}`. `test_finish_uppercase_requested_session_reads_lowercase_rollout` -> `assert None == 19368`.
  - GREEN: `export VIRTUAL_ENV=; uv run pytest tests/test_codex_driver.py` -> `109 passed`
- Final checks: `uv run ruff format ...` (2 files left unchanged), `uv run ruff check ...` (all checks passed), `uv run pyright ...` (0 errors).
