# Phase 1: Executor hook in run and check

## Goal & Outcome
- Plan Goal: `coding_agent_cli.run()` and `check()` take an optional `Executor` so a caller (Refract) can run a driver launch outside a local child process, for example on a remote host over SSH, while the library still builds argv and parses and classifies events.
- Phase Outcome: `coding_agent_cli.run(req, executor=x)` and `coding_agent_cli.check(driver, executor=x)` work through `x` with unchanged parsing and classification. Without an executor, behavior is unchanged.

## Context & Architecture
- Code root: `/home/ngosi/projects/coding-agent-cli` | Records root: `/home/ngosi/projects/coding-agent-cli` | Branch: `feat/executor-hook` | Base: `refs/plans/executor-hook/phase-01/base`
- Prior State: baseline at 2ced50c (release 0.3.0): ruff format/check pass, pyright 0 errors, pytest 820 passed, 1 skipped, 4 deselected.
- Code Context:
  - `src/coding_agent_cli/driver.py`: `CliDriver.check` (local `shutil.which`, `(path, mtime)` cache `_check_cache`, runs `--version` and `--help` via `run_transport`). `CliDriver.run` validates the request, resolves the executable with `shutil.which`, creates `tmp` with `tempfile.mkdtemp`, calls `self.launch(req, Path(executable), tmp)` returning `Launch(argv, stdin, read_back)`, calls `run_transport(list(launch.argv), on_line, stdin=..., env=req.env, cwd=str(req.cwd), max_line_bytes=self.max_line_bytes, timeout_s=req.timeout_s, idle_timeout_s=req.idle_timeout_s, cancel=cancel, on_spawn=on_spawn, cleanup_timeout_s=3.0, cleanup_hook=cleanup)`, where `cleanup` reads `launch.read_back` paths into `read_back` and removes tmp. After the transport, unless `outcome.spawn_failure`, it merges `self._post_exit_read_back(req, session_id)` (Codex reads rollout files under the local home) and calls `parser.finish(read_back)`, then builds `RunFacts` from the `TransportOutcome` and classifies.
  - `src/coding_agent_cli/_transport.py`: `TransportOutcome` frozen dataclass (stop_cause, returncode, stderr_tail, spawn_failure, spawn_failure_message, stdin_failure, stdin_failure_message, parser_failure_message, line_too_long, cleanup_incomplete, duration_s); `LineCallback = Callable[[StreamName, str], Awaitable[None]]`; `run_transport`.
  - `src/coding_agent_cli/api.py`: module-level `run(req, *, on_event, cancel, on_spawn, registry)` and `check(...)` that delegate to the registry driver.
  - `src/coding_agent_cli/_drivers/{claude,codex,pi,agy}.py`: each `launch(req, exe: Path, tmp: Path)`. Check whether any driver turns `exe` into a different string than the executor returned (for example `str(Path("/usr/bin/claude"))` on Windows yields backslashes).
  - Tests: `tests/toy_driver.py`, `tests/replay.py`, `tests/fixtures/`, `tests/test_driver_base.py`, `tests/test_api_contract.py`, `tests/test_readme.py` show existing patterns.
- Interfaces:
  - Creates `src/coding_agent_cli/executor.py`: `class ExecSpec` frozen slots kw_only dataclass: `argv: tuple[str, ...]`, `stdin: bytes | None`, `env: Mapping[str, str]`, `cwd: Path`, `tmp: Path`, `read_back: tuple[Path, ...]`, `timeout_s: float | None`, `idle_timeout_s: float | None`, `max_line_bytes: int`.
  - Creates `class ExecOutcome`: the fields of `TransportOutcome` plus `read_back: Mapping[Path, bytes]` (default empty). Reuse rather than duplicate where the type system allows.
  - Creates `class Executor(Protocol)`: `async def which(self, name: str, env: Mapping[str, str]) -> str | None` and `async def run(self, spec: ExecSpec, on_line: Callable[[Literal["stdout", "stderr"], str], Awaitable[None]], *, cancel: asyncio.Event | None, on_spawn: Callable[[int], Awaitable[None] | None] | None) -> ExecOutcome`.
  - Changes `api.run(req, *, on_event=None, cancel=None, on_spawn=None, registry=None, executor: Executor | None = None) -> Result`.
  - Changes `api.check(...)`: keep the current parameters and add `executor: Executor | None = None`.

## Invariants & Boundaries
- Preserve: every existing public signature and behavior without an executor; all 820 baseline tests.
- With an executor: no local `shutil.which`, `stat`, or spawn of the CLI; `_post_exit_read_back` is skipped; `check` does not use `_check_cache`; `tmp` is still a local temp dir created before `executor.run` and removed after it on every path; `cancel` and `on_spawn` pass through unchanged; argv[0] is exactly the string `which` returned.
- `which` returning None gives `MISSING_CLI` like a local miss. An exception from `executor.run` is classified as a spawn failure with the exception text.
- Out of Scope: any SSH code; `CHANGELOG.md` (release-please writes it); version bumps; new dependencies; `pytest -m live`.

## Files
Allowed production and test paths:
- `src/coding_agent_cli/executor.py` (create: ExecSpec, ExecOutcome, Executor)
- `src/coding_agent_cli/driver.py` (modify: executor path in run and check)
- `src/coding_agent_cli/api.py` (modify: thread executor)
- `src/coding_agent_cli/__init__.py` (modify: export Executor, ExecSpec, ExecOutcome)
- `src/coding_agent_cli/_transport.py` (modify only if needed to share the outcome type)
- `src/coding_agent_cli/_drivers/claude.py`, `codex.py`, `pi.py`, `agy.py` (modify only if a driver mangles `exe`)
- `README.md` (modify: "Custom executors" section)
- `tests/test_executor.py` (create)
- `tests/test_api_contract.py`, `tests/test_readme.py` (modify only if their assertions cover public names or README sections)

Worker-owned phase records:
- `/home/ngosi/projects/coding-agent-cli/docs/plans/executor-hook/phase-01/notes.md` (append `## Task <M>` blocks)
- `/home/ngosi/projects/coding-agent-cli/docs/plans/executor-hook/phase-01/journal.md` (append `# EXTERNAL RESPONSE` under `## Implementation Response`)

Read-only / Forbidden:
- Do not edit `PLAN.md`, `DESIGN.md`, `.handover.md`, `prompt.md`, other phases, dependencies, `uv.lock`, `CHANGELOG.md`, or secrets. Do not commit.

## Tasks
- task-1: Write `tests/test_executor.py` first with a fake executor that records `ExecSpec` and replays each driver's existing fixture lines. Assert: argv[0] equals the string `which` returned (use `"/usr/bin/claude"` style POSIX paths so a Windows run proves no `Path` mangling); stdin, env, cwd; `tmp` exists during `run` and holds the files `launch()` wrote, and is removed afterwards; read-back bytes reach `parser.finish`; `which` -> None gives `MISSING_CLI`; an executor exception gives a spawn failure; the `Result` equals the local path's result for the same fixture; `check` with an executor returns capabilities from the executor's `--version` output without touching the local cache. Run it RED.
- task-2: Add `executor.py`; wire `CliDriver.run` and `CliDriver.check` and `api.run`/`api.check` per the invariants. GREEN.
- task-3: Export the three names from `coding_agent_cli`; add a README section "Custom executors" stating the contract, the skipped post-exit read-back, and the absent Codex context telemetry; update `tests/test_api_contract.py` / `tests/test_readme.py` if they pin public names or sections.

## Done When
- `from coding_agent_cli import Executor, ExecSpec, ExecOutcome` works.
- `tests/test_executor.py` passes and covers every task-1 assertion.
- Run from `/home/ngosi/projects/coding-agent-cli`, once each:
  - `uv run pytest tests/test_executor.py tests/test_api_contract.py tests/test_readme.py -q`
- For final verification, run only the commands listed above. The Coordinator runs the other phase `Verification Checks`.

## Rules
Read and follow these bundled contracts:
- Contract: `/home/ngosi/projects/refract/plugin/shared/worker-contract.md`
- Response: `/home/ngosi/projects/refract/plugin/shared/erp.md`
- Notes: `/home/ngosi/projects/refract/plugin/shared/notes-template.md`
- Journal: `/home/ngosi/projects/refract/plugin/shared/journal-template.md`

Role boundary: You are the phase implementer, not Coordinator. Edit code only in `/home/ngosi/projects/coding-agent-cli`; write phase records only under `/home/ngosi/projects/coding-agent-cli/docs/plans/executor-hook/phase-01/`. Leave Coordinator skills and Refract job submission to the Coordinator.

## Response Format
Append the complete `# EXTERNAL RESPONSE` block to `/home/ngosi/projects/coding-agent-cli/docs/plans/executor-hook/phase-01/journal.md`, then return that block and the matching status line from `erp.md`.
