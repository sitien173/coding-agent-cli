# Executor Hook Plan

**Design:** [DESIGN.md](DESIGN.md)
**Context key:** `executor-hook`
**Base:** `refs/plans/executor-hook/base` (`2ced50cd67c0316a83348beeba69f3d6fffcad96`)
**Commit:** `feat: add an executor hook that runs launches outside a local child process`

## Outcome & Scope

`run()` and `check()` take an optional `Executor`. Without one, behavior and every existing test are unchanged. Out of scope: any SSH code, the release itself (release-please and the user publish it), CHANGELOG.md edits (release-please writes it).

## Baseline Evidence

- `uv run ruff format --check`: 135 files already formatted
- `uv run ruff check`: all checks passed
- `uv run pyright`: 0 errors
- `uv run pytest`: 820 passed, 1 skipped, 4 deselected

### Phase 1: Executor hook in run and check

**Phase Request:** Add a public execution hook so a caller can run a driver launch outside a local child process. Use cases: (1) a caller passes `executor=` to `run()` and the executor resolves and runs the CLI; (2) a caller passes `executor=` to `check()` and gets capabilities from the executor; (3) no executor keeps today's behavior.
**Goal:** `coding_agent_cli.run(req, executor=x)` and `coding_agent_cli.check(driver, executor=x)` work through `x` with unchanged parsing and classification.
**Depends on:** none
**Invariants & Boundaries:** Existing public signatures keep working. Local path unchanged. No new dependency. `CHANGELOG.md` untouched. Live tests not run.
**Files:**
- Create: `src/coding_agent_cli/executor.py`
- Modify: `src/coding_agent_cli/driver.py`
- Modify: `src/coding_agent_cli/api.py`
- Modify: `src/coding_agent_cli/__init__.py`
- Modify: `src/coding_agent_cli/_transport.py`
- Modify: `src/coding_agent_cli/_drivers/claude.py`, `codex.py`, `pi.py`, `agy.py` only if a driver mangles `exe` for a POSIX path on Windows
- Modify: `README.md`
- Create: `tests/test_executor.py`
- Modify: `tests/test_api_contract.py`, `tests/test_readme.py` if their assertions cover the public names or README sections
**Interfaces:**
- Creates: `src/coding_agent_cli/executor.py`: `class ExecSpec` frozen slots kw_only dataclass with `argv: tuple[str, ...]`, `stdin: bytes | None`, `env: Mapping[str, str]`, `cwd: Path`, `tmp: Path`, `read_back: tuple[Path, ...]`, `timeout_s: float | None`, `idle_timeout_s: float | None`, `max_line_bytes: int`
- Creates: `src/coding_agent_cli/executor.py`: `class ExecOutcome` = the fields of `_transport.TransportOutcome` plus `read_back: Mapping[Path, bytes]` (default empty)
- Creates: `src/coding_agent_cli/executor.py`: `class Executor(Protocol)` with `async def which(self, name: str, env: Mapping[str, str]) -> str | None` and `async def run(self, spec: ExecSpec, on_line: Callable[[Literal["stdout", "stderr"], str], Awaitable[None]], *, cancel: asyncio.Event | None, on_spawn: Callable[[int], Awaitable[None] | None] | None) -> ExecOutcome`
- Changes: `api.run(req, *, on_event=None, cancel=None, on_spawn=None, registry=None, executor: Executor | None = None) -> Result`
- Changes: `api.check(driver, *, executable=None, env=None, refresh=False, registry=None, executor: Executor | None = None) -> Capabilities` (keep the current parameter list and add `executor`)
**Tasks:**
1. Write `tests/test_executor.py` first with a fake executor that records `ExecSpec` and replays each driver's existing fixture lines. Assert argv[0] equals the string `which` returned (use `"/usr/bin/claude"` so a Windows run proves no `Path` mangling), stdin, env, cwd, a `tmp` that exists during `run` and holds the files `launch()` wrote, read-back bytes reaching `parser.finish`, `which` -> None giving `MISSING_CLI`, an executor exception giving a spawn failure, and a `Result` equal to the local path's result for the same fixture.
2. Add `executor.py`. Make `CliDriver.run` use `executor.which` and `executor.run` when given, skip `_post_exit_read_back`, and keep `run_transport` otherwise. Make `CliDriver.check` use the executor for `--version` and `--help` without the local cache. Thread `executor` through `api.run` and `api.check`.
3. Export `Executor`, `ExecSpec`, `ExecOutcome` from `coding_agent_cli`. Add a README section "Custom executors" that states the contract, the skipped post-exit read-back, and the absent Codex context telemetry.
**Acceptance Criteria:**
- `from coding_agent_cli import Executor, ExecSpec, ExecOutcome` works.
- `tests/test_executor.py` passes on Linux, and its argv[0] assertion holds by construction on Windows.
- All 820 baseline tests still pass.
**Reviewer Checklist:**
- No local `shutil.which`, `stat`, or spawn on the executor path.
- `tmp` is created before `executor.run` and removed after it, on success and on exception.
- Cancellation and `on_spawn` are passed through unchanged.
- No behavior change without an executor.
**Worker Checks:**
- `uv run pytest tests/test_executor.py tests/test_api_contract.py tests/test_readme.py -q`
**Verification Checks:**
- `uv run ruff format --check`
- `uv run ruff check`
- `uv run pyright`
- `uv run pytest`
