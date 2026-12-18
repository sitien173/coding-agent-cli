"""Public extension API for coding-agent CLI drivers."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar, Literal, Protocol, cast, final

from ._args import validate_args, validate_request
from ._transport import ParserFailure, TransportOutcome, run_transport
from .events import (
    Event,
    MessageCompleted,
    MessageStarted,
    RawEvent,
    RunCompleted,
    SessionIdentified,
    TextDelta,
    UsageUpdated,
)
from .executor import ExecSpec, Executor
from .types import Capabilities, Diagnostic, ErrorCode, Request, Result, Usage

_check_cache: dict[tuple[Path, int], Capabilities] = {}


@dataclass(frozen=True, slots=True, kw_only=True)
class Launch:
    argv: tuple[str, ...]
    stdin: bytes | None = None
    read_back: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Facts:
    final_text: str | None = None
    session_id: str | None = None
    model: str | None = None
    usage: Usage = Usage()
    cost_usd: float | None = None
    num_turns: int | None = None
    stop_reason: str | None = None
    error: Diagnostic | None = None
    error_text: str = ""


class Parser(Protocol):
    def feed_json(self, obj: dict[str, Any]) -> Iterable[Event]: ...

    def feed_text(self, line: str, *, stream: Literal["stdout", "stderr"]) -> Iterable[Event]: ...

    def finish(self, read_back: Mapping[Path, bytes]) -> Facts: ...


class RequestError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _CallerFailure(Exception):
    def __init__(self, original: Exception) -> None:
        super().__init__(original)
        self.original = original


class _ParserCallbackFailure(Exception):
    pass


class CliDriver(ABC):
    name: ClassVar[str]
    executable: ClassVar[str]
    max_line_bytes: ClassVar[int] = 16 * 1024 * 1024

    @abstractmethod
    def launch(self, req: Request, exe: Path, tmp: Path) -> Launch: ...

    @abstractmethod
    def parser(self, req: Request) -> Parser: ...

    def _post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]:
        """Return bytes that the driver reads after the process exits and before ``Parser.finish``."""
        return {}

    @final
    async def check(
        self,
        *,
        executable: str | None = None,
        env: Mapping[str, str] | None = None,
        refresh: bool = False,
        executor: Executor | None = None,
    ) -> Capabilities:
        name = self.executable if executable is None else executable
        if executor is not None:
            try:
                resolved = await executor.which(name, env or {})
            except Exception:
                return Capabilities(available=False)
            if resolved is None:
                return Capabilities(available=False)
            with tempfile.TemporaryDirectory(prefix="coding-agent-cli-") as directory:
                version = ""
                success = True
                for arg in ("--version", "--help"):
                    output: list[str] = []
                    errors: list[str] = []

                    async def collect_remote(
                        stream: Literal["stdout", "stderr"],
                        line: str,
                        *,
                        stdout: list[str] = output,
                        stderr: list[str] = errors,
                    ) -> None:
                        (stdout if stream == "stdout" else stderr).append(line)

                    spec = ExecSpec(
                        argv=(resolved, arg),
                        stdin=None,
                        env=env or {},
                        cwd=Path("."),
                        tmp=Path(directory),
                        read_back=(),
                        timeout_s=5,
                        idle_timeout_s=None,
                        max_line_bytes=self.max_line_bytes,
                    )
                    try:
                        async with asyncio.timeout(16):
                            outcome = await executor.run(spec, collect_remote, cancel=None, on_spawn=None)
                    except Exception:
                        success = False
                        break
                    if outcome.stop_cause != "exited" or outcome.returncode != 0 or outcome.spawn_failure is not None:
                        success = False
                        break
                    if arg == "--version":
                        version = output[0] if output else errors[0] if errors else ""
                return Capabilities(
                    available=success,
                    executable=Path(resolved),
                    version=version or None,
                    structured_streaming=True if success else None,
                )
        resolved = shutil.which(name, path=(env or {}).get("PATH", os.environ.get("PATH", "")))
        if resolved is None:
            return Capabilities(available=False)
        path = Path(resolved).resolve()
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            return Capabilities(available=False)
        key = (path, mtime)
        if not refresh and key in _check_cache:
            return _check_cache[key]
        version = ""
        success = True
        for arg in ("--version", "--help"):
            output: list[str] = []
            errors: list[str] = []

            async def collect(
                stream: str, line: str, *, stdout: list[str] = output, stderr: list[str] = errors
            ) -> None:
                (stdout if stream == "stdout" else stderr).append(line)

            async with asyncio.timeout(16):
                outcome = await run_transport([str(path), arg], collect, env=env, timeout_s=5)
            if outcome.stop_cause != "exited" or outcome.returncode != 0 or outcome.spawn_failure is not None:
                success = False
                break
            if arg == "--version":
                version = output[0] if output else errors[0] if errors else ""
        capabilities = Capabilities(
            available=success,
            executable=path,
            version=version or None,
            structured_streaming=True if success else None,
        )
        if success:
            _check_cache[key] = capabilities
        return capabilities

    @final
    async def run(
        self,
        req: Request,
        *,
        on_event: Callable[[Event], Awaitable[None] | None] | None = None,
        cancel: asyncio.Event | None = None,
        on_spawn: Callable[[int], Awaitable[None] | None] | None = None,
        executor: Executor | None = None,
    ) -> Result:
        """Run one request with supervised process and temporary-file cleanup."""
        from ._classify import RunFacts, classify

        error = validate_request(req) if executor is None else validate_args(req.args)
        if error is not None:
            return await self._complete(classify(RunFacts(request_error=error), Facts(), text=""), on_event)
        if cancel is not None and cancel.is_set():
            return await self._complete(classify(RunFacts(stop_cause="cancelled"), Facts(), text=""), on_event)
        exe_name = self.executable if req.executable is None else req.executable
        if executor is None:
            executable = shutil.which(exe_name, path=req.env.get("PATH", os.environ.get("PATH", "")))
        else:
            cancelled = False
            try:
                if cancel is None:
                    executable = await executor.which(exe_name, req.env)
                else:
                    lookup = asyncio.create_task(executor.which(exe_name, req.env))
                    cancellation = asyncio.create_task(cancel.wait())
                    try:
                        await asyncio.wait((lookup, cancellation), return_when=asyncio.FIRST_COMPLETED)
                        cancelled = cancel.is_set()
                        executable = None if cancelled else await lookup
                    finally:
                        for task in (lookup, cancellation):
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(lookup, cancellation, return_exceptions=True)
            except Exception as exc:
                spawn = Diagnostic(code=ErrorCode.SPAWN_FAILED, message=str(exc))
                return await self._complete(classify(RunFacts(spawn_error=spawn), Facts(), text=""), on_event)
            if cancelled:
                return await self._complete(classify(RunFacts(stop_cause="cancelled"), Facts(), text=""), on_event)
        if executable is None:
            spawn = Diagnostic(code=ErrorCode.MISSING_CLI, message=f"executable {exe_name!r} was not found")
            return await self._complete(classify(RunFacts(spawn_error=spawn), Facts(), text=""), on_event)

        tmp = Path(tempfile.mkdtemp(prefix="coding-agent-cli-"))
        outcome: TransportOutcome | None = None
        parser: Parser | None = None
        launch: Launch | None = None
        facts = Facts()
        current: list[str] = []
        open_messages: list[str | None] = []
        sequence = 0
        parser_error: str | None = None
        request_error: Diagnostic | None = None
        cleanup_failed = False
        read_back: dict[Path, bytes] = {}
        seen_session_id: str | None = None
        last_usage: Usage | None = None

        def record_cleanup_error(function: Callable[..., Any], path: str, error: BaseException) -> None:
            nonlocal cleanup_failed
            cleanup_failed = True

        def remove_tmp() -> None:
            if tmp.exists():
                shutil.rmtree(tmp, onexc=record_cleanup_error)

        def cleanup() -> None:
            if launch is not None:
                for path in launch.read_back:
                    try:
                        read_back[path] = path.read_bytes()
                    except OSError:
                        continue
            remove_tmp()

        async def emit(event: Event) -> None:
            nonlocal sequence, seen_session_id, last_usage
            sequence += 1
            if isinstance(event, SessionIdentified):
                seen_session_id = event.session_id
            elif isinstance(event, UsageUpdated):
                last_usage = event.usage
            if on_event is not None:
                result = on_event(replace(event, sequence=sequence))
                if result is not None:
                    await result

        try:
            try:
                launch = self.launch(req, Path(executable), tmp)
            except RequestError as exc:
                request_error = Diagnostic(code=exc.code, message=exc.message)
                outcome = TransportOutcome(stop_cause="exited")
            else:
                assert launch is not None
                try:
                    parser = self.parser(req)
                except Exception as exc:
                    parser_error = f"{type(exc).__name__}: {exc}"
                    outcome = TransportOutcome(stop_cause="exited")
                else:

                    async def deliver(event: Event) -> None:
                        # The transport treats ParserFailure as parser-origin, so hide caller ones from it.
                        try:
                            await emit(event)
                        except Exception as exc:
                            raise _CallerFailure(exc) from exc

                    async def on_line(stream: Literal["stdout", "stderr"], line: str) -> None:
                        nonlocal current, parser_error
                        obj: Any = None
                        is_json = False
                        if stream == "stdout":
                            try:
                                obj = json.loads(line)
                                is_json = isinstance(obj, dict)
                            except json.JSONDecodeError:
                                pass
                        if req.raw_events and is_json:
                            await deliver(RawEvent(stream="stdout", data=obj))
                        try:
                            produced = parser.feed_json(obj) if is_json else parser.feed_text(line, stream=stream)
                            iterator = iter(produced)
                        except Exception as exc:
                            parser_error = f"{type(exc).__name__}: {exc}"
                            raise ParserFailure(parser_error) from exc
                        while True:
                            try:
                                event = next(iterator)
                            except StopIteration:
                                break
                            except Exception as exc:
                                parser_error = f"{type(exc).__name__}: {exc}"
                                raise ParserFailure(parser_error) from exc
                            if isinstance(event, RunCompleted):
                                parser_error = "parser must not emit RunCompleted"
                                raise ParserFailure(parser_error)
                            if isinstance(event, MessageStarted):
                                current = []
                                open_messages.append(event.entity_id)
                            elif isinstance(event, MessageCompleted):
                                try:
                                    open_messages.remove(event.entity_id)
                                except ValueError:
                                    pass
                            elif isinstance(event, TextDelta):
                                current.append(event.text)
                            await deliver(event)

                    try:
                        if executor is None:
                            outcome = await run_transport(
                                list(launch.argv),
                                on_line,
                                stdin=launch.stdin,
                                env=req.env,
                                cwd=str(req.cwd),
                                max_line_bytes=self.max_line_bytes,
                                timeout_s=req.timeout_s,
                                idle_timeout_s=req.idle_timeout_s,
                                cancel=cancel,
                                on_spawn=on_spawn,
                                cleanup_timeout_s=3.0,
                                cleanup_hook=cleanup,
                            )
                        else:

                            async def remote_line(stream: Literal["stdout", "stderr"], line: str) -> None:
                                try:
                                    await on_line(stream, line)
                                except ParserFailure as exc:
                                    raise _ParserCallbackFailure(str(exc)) from exc

                            async def remote_spawn(pid: int) -> None:
                                assert on_spawn is not None
                                try:
                                    result = on_spawn(pid)
                                    if result is not None:
                                        await result
                                except Exception as exc:
                                    raise _CallerFailure(exc) from exc

                            argv = launch.argv
                            if argv and argv[0] == os.fspath(Path(executable)):
                                argv = (executable, *argv[1:])
                            spec = ExecSpec(
                                argv=argv,
                                stdin=launch.stdin,
                                env=req.env,
                                cwd=req.cwd,
                                tmp=tmp,
                                read_back=launch.read_back,
                                timeout_s=req.timeout_s,
                                idle_timeout_s=req.idle_timeout_s,
                                max_line_bytes=self.max_line_bytes,
                            )
                            try:
                                remote_outcome = await executor.run(
                                    spec,
                                    remote_line,
                                    cancel=cancel,
                                    on_spawn=remote_spawn if on_spawn is not None else None,
                                )
                            except _CallerFailure:
                                raise
                            except _ParserCallbackFailure as exc:
                                outcome = TransportOutcome(stop_cause="exited", parser_failure_message=str(exc))
                            except ExceptionGroup as exc:
                                caller = exc.subgroup(_CallerFailure)
                                parser_group, independent = exc.split(_ParserCallbackFailure)
                                if caller is not None:
                                    first: BaseException = caller
                                    while isinstance(first, BaseExceptionGroup):
                                        first = first.exceptions[0]
                                    assert isinstance(first, _CallerFailure)
                                    raise first from None
                                if independent is not None:
                                    pending: list[BaseException] = [independent]
                                    messages: list[str] = []
                                    while pending:
                                        leaf = pending.pop()
                                        if isinstance(leaf, BaseExceptionGroup):
                                            pending.extend(reversed(leaf.exceptions))
                                        else:
                                            messages.append(str(leaf) or type(leaf).__name__)
                                    outcome = TransportOutcome(
                                        stop_cause="exited",
                                        spawn_failure=ErrorCode.SPAWN_FAILED,
                                        spawn_failure_message="; ".join(messages),
                                    )
                                else:
                                    outcome = TransportOutcome(
                                        stop_cause="exited", parser_failure_message=str(parser_group)
                                    )
                            except Exception as exc:
                                outcome = TransportOutcome(
                                    stop_cause="exited",
                                    spawn_failure=ErrorCode.SPAWN_FAILED,
                                    spawn_failure_message=str(exc),
                                )
                            else:
                                outcome = remote_outcome
                                read_back.update(remote_outcome.read_back)
                    except _CallerFailure as exc:
                        raise exc.original from None
                    hook_error: str | None = None
                    if not outcome.spawn_failure and executor is None:
                        try:
                            extra = dict(self._post_exit_read_back(req, seen_session_id or req.session_id))
                        except Exception as exc:
                            hook_error = f"{type(exc).__name__}: {exc}"
                            parser_error = (
                                hook_error
                                if parser_error is None
                                else f"{parser_error}; post-exit read-back: {hook_error}"
                            )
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
                    if facts.usage != Usage() and facts.usage != last_usage:
                        await emit(UsageUpdated(usage=facts.usage))
        finally:
            remove_tmp()

        text = "".join(current)
        assert outcome is not None
        spawn_code = None
        if outcome.spawn_failure or (executor is not None and outcome.spawn_failure is not None):
            try:
                spawn_code = ErrorCode(outcome.spawn_failure)
            except ValueError:
                spawn_code = ErrorCode.SPAWN_FAILED
        run_facts = RunFacts(
            stop_cause=cast(Literal["exited", "cancelled", "timeout", "idle_timeout"], outcome.stop_cause or "exited"),
            returncode=outcome.returncode,
            stderr_tail=outcome.stderr_tail,
            request_error=request_error,
            spawn_error=(
                Diagnostic(code=spawn_code, message=outcome.spawn_failure_message) if spawn_code is not None else None
            ),
            stdin_failed=outcome.stdin_failure_message if outcome.stdin_failure else None,
            parser_error=parser_error or outcome.parser_failure_message or None,
            cleanup_incomplete=cleanup_failed or outcome.cleanup_incomplete,
            line_too_long=outcome.line_too_long,
            duration_s=outcome.duration_s,
        )
        result = classify(run_facts, facts, text=text)
        return await self._complete(result, on_event, sequence)

    @staticmethod
    async def _complete(
        result: Result,
        on_event: Callable[[Event], Awaitable[None] | None] | None,
        sequence: int = 0,
    ) -> Result:
        if on_event is not None:
            emitted = on_event(RunCompleted(result=result, sequence=sequence + 1))
            if emitted is not None:
                await emitted
        return result


__all__ = ["CliDriver", "Facts", "Launch", "Parser", "RequestError"]
