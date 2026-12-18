from __future__ import annotations

import asyncio
import inspect
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath
from typing import Any

import pytest

import coding_agent_cli.driver as driver_module
from coding_agent_cli import CliDriver, DriverRegistry, ErrorCode, ExecOutcome, Facts, Launch, Request, check, run
from coding_agent_cli._transport import TransportOutcome

from .replay import FIXTURES, replay


def test_public_entry_points_accept_executor() -> None:
    assert "executor" in inspect.signature(run).parameters
    assert "executor" in inspect.signature(check).parameters


class FakeExecutor:
    def __init__(self, lines: tuple[str, ...] = (), resolved: str | None = "/usr/bin/remote") -> None:
        self.lines = lines
        self.resolved = resolved
        self.specs: list[Any] = []
        self.cancel: Any = None
        self.on_spawn: Any = None
        self.fail = False
        self.read_back: bytes | None = None

    async def which(self, name: str, env: Mapping[str, str]) -> str | None:
        return self.resolved

    async def run(self, spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        self.specs.append(spec)
        self.cancel, self.on_spawn = cancel, on_spawn
        assert spec.tmp.is_dir()
        if self.fail:
            raise RuntimeError("remote failed")
        if spec.argv[-1] == "--version":
            await on_line("stdout", "remote 1.0")
        elif spec.argv[-1] != "--help":
            for line in self.lines:
                await on_line("stdout", line)
        data = {p: self.read_back for p in spec.read_back} if self.read_back is not None else {}
        return ExecOutcome(stop_cause="exited", returncode=0, read_back=data)


@pytest.mark.parametrize(
    "name,version", [("claude", "2.1.296"), ("codex", "0.169.0"), ("pi", "1.5.2"), ("agy", "1.5.9")]
)
async def test_fixture_replay_matches_local(name: str, version: str, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = DriverRegistry()
    driver = registry.get(name)
    req = Request(driver=name, prompt="hello", cwd=Path.cwd(), env={"CUSTOM": "value"})
    lines = tuple((FIXTURES / name / version / "plain.stdout.jsonl").read_text().splitlines())
    executor = FakeExecutor(lines, f"/usr/bin/{name}")
    cancel = asyncio.Event()

    def spawned(pid: int) -> None:
        pass

    monkeypatch.setattr(
        driver_module.shutil, "which", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("local which"))
    )
    result = await run(req, registry=registry, executor=executor, cancel=cancel, on_spawn=spawned)
    spec = executor.specs[0]
    assert spec.argv[0] == f"/usr/bin/{name}"
    assert spec.env == req.env and spec.cwd == req.cwd
    assert spec.stdin == driver.launch(req, Path(executor.resolved or ""), Path.cwd()).stdin
    assert not spec.tmp.exists()
    assert executor.cancel is cancel and callable(executor.on_spawn)
    _, expected = replay(driver.parser(req), name, version, "plain")
    assert result == expected

    async def local_transport(argv: Any, on_line: Any, **kwargs: Any) -> TransportOutcome:
        for line in lines:
            await on_line("stdout", line)
        kwargs["cleanup_hook"]()
        return TransportOutcome(stop_cause="exited", returncode=0)

    monkeypatch.setattr(driver_module.shutil, "which", lambda *a, **kw: f"/usr/bin/{name}")
    monkeypatch.setattr(driver_module, "run_transport", local_transport)
    monkeypatch.setattr(driver, "_post_exit_read_back", lambda *a: {})
    assert result == await run(req, registry=registry)


class ReadDriver(CliDriver):
    name = "read"
    executable = "read"

    def launch(self, req: Request, exe: Path, tmp: Path) -> Launch:
        (tmp / "input").write_bytes(b"input")
        return Launch(argv=(str(exe),), stdin=b"payload", read_back=(tmp / "output",))

    def parser(self, req: Request) -> Any:
        class Parser:
            def feed_json(self, obj: Any) -> tuple:
                return ()

            def feed_text(self, line: str, *, stream: str) -> tuple:
                return ()

            def finish(self, read_back: Any) -> Facts:
                return Facts(final_text=next(iter(read_back.values())).decode())

        return Parser()

    def _post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]:
        raise AssertionError("local read-back")


async def test_read_back_and_temp_cleanup() -> None:
    registry = DriverRegistry(builtins=False)
    registry.register("read", ReadDriver())
    executor = FakeExecutor()
    executor.read_back = b"remote output"
    original = executor.run

    async def verify(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        assert (spec.tmp / "input").read_bytes() == b"input"
        return await original(spec, on_line, cancel=cancel, on_spawn=on_spawn)

    executor.run = verify
    result = await run(Request(driver="read", prompt="hello", cwd=Path.cwd()), registry=registry, executor=executor)
    assert result.text == "remote output"
    assert executor.specs[0].stdin == b"payload"
    assert not executor.specs[0].tmp.exists()


async def test_missing_and_exception() -> None:
    req = Request(driver="claude", prompt="hello", cwd=Path.cwd())
    executor = FakeExecutor(resolved=None)
    result = await run(req, executor=executor)
    assert result.error is not None and result.error.code == ErrorCode.MISSING_CLI
    executor.resolved = "/usr/bin/claude"
    executor.fail = True
    result = await run(req, executor=executor)
    assert result.error is not None and result.error.code == ErrorCode.SPAWN_FAILED
    assert "remote failed" in result.error.message
    assert not executor.specs[0].tmp.exists()


async def test_remote_check_bypasses_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    executor = FakeExecutor(resolved="/usr/bin/claude")
    monkeypatch.setattr(
        driver_module.shutil, "which", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("local which"))
    )
    before = dict(driver_module._check_cache)
    for _ in range(2):
        capabilities = await check("claude", executor=executor)
        assert capabilities.available and capabilities.version == "remote 1.0"
    assert len(executor.specs) == 4 and driver_module._check_cache == before
    assert all(not spec.tmp.exists() for spec in executor.specs)


async def test_remote_cwd_and_probe_directory(tmp_path: Path) -> None:
    remote = tmp_path / "remote-only"
    executor = FakeExecutor()
    req = Request(driver="claude", prompt="hello", cwd=remote)
    await run(req, executor=executor)
    assert executor.specs and executor.specs[0].cwd == remote
    local = await run(req)
    assert local.error is not None and local.error.code == ErrorCode.BAD_CWD
    await check("claude", executor=executor)
    assert all(spec.cwd == Path(".") for spec in executor.specs[1:])


@pytest.mark.parametrize("operation", ["run", "check"])
async def test_which_exception_is_classified(operation: str) -> None:
    executor = FakeExecutor()

    async def broken(name: str, env: Mapping[str, str]) -> str | None:
        raise RuntimeError("lookup exploded")

    executor.which = broken
    if operation == "run":
        result = await run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor)
        assert result.error is not None and result.error.code == ErrorCode.SPAWN_FAILED
        assert "lookup exploded" in result.error.message
    else:
        assert not (await check("claude", executor=executor)).available


@pytest.mark.parametrize("operation", ["run", "check"])
async def test_which_task_cancellation_propagates(operation: str) -> None:
    executor = FakeExecutor()

    async def cancelled(name: str, env: Mapping[str, str]) -> str | None:
        raise asyncio.CancelledError()

    executor.which = cancelled
    with pytest.raises(asyncio.CancelledError):
        if operation == "run":
            await run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor)
        else:
            await check("claude", executor=executor)


async def test_cancel_during_lookup_waits_for_cleanup() -> None:
    executor = FakeExecutor()
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def lookup(name: str, env: Mapping[str, str]) -> str | None:
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        return None

    executor.which = lookup
    cancel = asyncio.Event()
    task = asyncio.create_task(
        run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor, cancel=cancel)
    )
    await started.wait()
    cancel.set()
    try:
        result = await asyncio.wait_for(task, timeout=0.5)
    finally:
        if not task.done():
            task.cancel()
    assert result.error is not None and result.error.code == ErrorCode.CANCELLED
    assert cleaned.is_set() and not executor.specs


async def test_wrapper_argv_is_preserved() -> None:
    class Wrapper(ReadDriver):
        def launch(self, req: Request, exe: Path, tmp: Path) -> Launch:
            return Launch(argv=("wrapper", "--", str(PureWindowsPath(exe))))

    registry = DriverRegistry(builtins=False)
    driver = Wrapper()
    registry.register("read", driver)
    executor = FakeExecutor()
    req = Request(driver="read", prompt="hi", cwd=Path.cwd())
    expected = driver.launch(req, Path("/usr/bin/remote"), Path.cwd()).argv
    await run(req, registry=registry, executor=executor)
    assert executor.specs[0].argv == expected


@pytest.mark.parametrize("async_callback", [False, True])
async def test_spawn_callback_exception_propagates_after_cleanup(async_callback: bool) -> None:
    executor = FakeExecutor()

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        executor.specs.append(spec)
        value = on_spawn(123)
        if value is not None:
            await value
        return ExecOutcome(stop_cause="exited", returncode=0)

    executor.run = execute

    def sync_spawn(pid: int) -> None:
        raise ValueError("spawn callback failed")

    async def async_spawn(pid: int) -> None:
        raise ValueError("spawn callback failed")

    with pytest.raises(ValueError, match="spawn callback failed"):
        await run(
            Request(driver="claude", prompt="hi", cwd=Path.cwd()),
            executor=executor,
            on_spawn=async_spawn if async_callback else sync_spawn,
        )
    assert not executor.specs[0].tmp.exists()


@pytest.mark.parametrize("failure", ["transport", "parser"])
async def test_parser_failure_origin(failure: str) -> None:
    from coding_agent_cli._transport import ParserFailure

    executor = FakeExecutor()

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        if failure == "transport":
            raise ParserFailure("executor failure")
        await on_line("stdout", "line")
        return ExecOutcome(stop_cause="exited", returncode=0)

    executor.run = execute

    class Broken(ReadDriver):
        def parser(self, req: Request) -> Any:
            class Parser:
                def feed_text(self, line: str, *, stream: str) -> tuple:
                    raise ValueError("parser failure")

                def finish(self, read_back: Any) -> Facts:
                    return Facts()

            return Parser()

    registry = DriverRegistry(builtins=False)
    registry.register("read", Broken())
    result = await run(Request(driver="read", prompt="hi", cwd=Path.cwd()), registry=registry, executor=executor)
    assert result.error is not None
    assert result.error.code == (ErrorCode.SPAWN_FAILED if failure == "transport" else ErrorCode.PARSER_ERROR)


async def test_unknown_spawn_failure_code() -> None:
    executor = FakeExecutor()

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        return ExecOutcome(spawn_failure="alien", spawn_failure_message="remote error")

    executor.run = execute
    result = await run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor)
    assert result.error is not None and result.error.code == ErrorCode.SPAWN_FAILED
    assert result.error.message == "remote error"


async def test_check_help_failure_preserves_version() -> None:
    executor = FakeExecutor()
    original = executor.run

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        if spec.argv[-1] == "--help":
            return ExecOutcome(stop_cause="exited", returncode=1)
        return await original(spec, on_line, cancel=cancel, on_spawn=on_spawn)

    executor.run = execute
    result = await check("claude", executor=executor)
    assert not result.available and result.version == "remote 1.0"
    assert result.structured_streaming is None


@pytest.mark.parametrize(
    "terms",
    [
        ("probe directory", "cwd may be ignored"),
        ("stream order", "before returning or raising"),
        ("ErrorCode", "spawn_failure"),
    ],
)
def test_executor_contract_documentation(terms: tuple[str, str]) -> None:
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert all(term in readme for term in terms)


def test_executor_module_exports() -> None:
    import coding_agent_cli.executor as module

    assert getattr(module, "__all__", None) == ["ExecOutcome", "ExecSpec", "Executor"]


async def test_cancel_after_lookup_before_waiter_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    cancel = asyncio.Event()
    executor = FakeExecutor(resolved=None)
    real_wait = asyncio.wait

    async def race_wait(tasks: Any, *, return_when: Any) -> Any:
        done, pending = await real_wait(tasks, return_when=return_when)
        assert len(done) == 1 and len(pending) == 1
        cancel.set()
        return done, pending

    monkeypatch.setattr(driver_module.asyncio, "wait", race_wait)
    result = await run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor, cancel=cancel)
    assert result.error is not None and result.error.code == ErrorCode.CANCELLED
    assert not executor.specs


@pytest.mark.parametrize("kind", ["spawn", "event", "parser", "executor", "mixed"])
async def test_task_group_failure_provenance(kind: str) -> None:
    executor = FakeExecutor()
    registry = DriverRegistry(builtins=False)

    class Broken(ReadDriver):
        def parser(self, req: Request) -> Any:
            class Parser:
                def feed_text(self, line: str, *, stream: str) -> tuple:
                    raise ValueError("parser broken")

                def finish(self, read_back: Any) -> Facts:
                    return Facts()

            return Parser()

    registry.register("read", Broken())

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        executor.specs.append(spec)

        async def spawn() -> None:
            await on_spawn(123)

        async def line() -> None:
            await on_line("stdout", "{}" if kind == "event" else "text")

        async def transport() -> None:
            raise RuntimeError("executor broken")

        async with asyncio.TaskGroup() as group:
            if kind in ("spawn", "mixed"):
                group.create_task(spawn())
            if kind in ("event", "parser", "mixed"):
                group.create_task(line())
            if kind == "executor":
                group.create_task(transport())
        return ExecOutcome(stop_cause="exited", returncode=0)

    executor.run = execute

    def fail_spawn(pid: int) -> None:
        raise ValueError("caller spawn failure")

    def fail_event(event: Any) -> None:
        if isinstance(event, driver_module.RawEvent):
            raise ValueError("caller event failure")

    req = Request(driver="read", prompt="hi", cwd=Path.cwd(), raw_events=kind == "event")
    if kind in ("spawn", "event", "mixed"):
        with pytest.raises(ValueError, match="caller (spawn|event) failure"):
            await run(
                req,
                registry=registry,
                executor=executor,
                on_spawn=fail_spawn,
                on_event=fail_event if kind == "event" else None,
            )
    else:
        result = await run(req, registry=registry, executor=executor)
        assert result.error is not None
        assert result.error.code == (ErrorCode.PARSER_ERROR if kind == "parser" else ErrorCode.SPAWN_FAILED)
    assert not executor.specs[0].tmp.exists()


async def test_falsy_spawn_callback_is_called() -> None:
    executor = FakeExecutor()
    called = []

    class Callback:
        def __bool__(self) -> bool:
            return False

        def __call__(self, pid: int) -> None:
            called.append(pid)

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        if on_spawn is not None:
            await on_spawn(123)
        return ExecOutcome(stop_cause="exited", returncode=0)

    executor.run = execute
    await run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor, on_spawn=Callback())
    assert called == [123]


async def test_empty_spawn_failure_is_failure() -> None:
    executor = FakeExecutor()

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        return ExecOutcome(stop_cause="exited", returncode=0, spawn_failure="", spawn_failure_message="empty code")

    executor.run = execute
    result = await run(Request(driver="claude", prompt="hi", cwd=Path.cwd()), executor=executor)
    assert result.error is not None and result.error.code == ErrorCode.SPAWN_FAILED
    assert result.error.message == "empty code"


@pytest.mark.parametrize("kind", ["executor", "mixed", "nested"])
async def test_executor_group_reports_independent_leaf_messages(kind: str) -> None:
    executor = FakeExecutor()
    registry = DriverRegistry(builtins=False)

    class Broken(ReadDriver):
        def parser(self, req: Request) -> Any:
            class Parser:
                def feed_text(self, line: str, *, stream: str) -> tuple:
                    raise ValueError("parser failure")

                def finish(self, read_back: Any) -> Facts:
                    return Facts()

            return Parser()

    registry.register("read", Broken())

    async def execute(spec: Any, on_line: Any, *, cancel: Any, on_spawn: Any) -> ExecOutcome:
        executor.specs.append(spec)
        if kind == "mixed":

            async def feed() -> None:
                await on_line("stdout", "text")

            async def fail() -> None:
                raise RuntimeError("transport offline")

            async with asyncio.TaskGroup() as group:
                group.create_task(feed())
                group.create_task(fail())
        if kind == "nested":
            raise ExceptionGroup(
                "outer summary",
                [ValueError("first leaf"), ExceptionGroup("inner summary", [RuntimeError("second leaf"), OSError()])],
            )
        raise ExceptionGroup("executor summary", [RuntimeError("transport offline")])

    executor.run = execute
    result = await run(Request(driver="read", prompt="hi", cwd=Path.cwd()), registry=registry, executor=executor)
    assert result.error is not None and result.error.code == ErrorCode.SPAWN_FAILED
    if kind == "nested":
        assert result.error.message == "first leaf; second leaf; OSError"
    else:
        assert result.error.message == "transport offline"
    assert not executor.specs[0].tmp.exists()
