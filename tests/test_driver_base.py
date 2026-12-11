from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, Literal

import pytest

from coding_agent_cli import (
    CliDriver,
    DriverRegistry,
    ErrorCode,
    Facts,
    Launch,
    MessageCompleted,
    MessageStarted,
    Outcome,
    Parser,
    RawEvent,
    Request,
    RequestError,
    Result,
    RunCompleted,
    SessionIdentified,
    TextDelta,
    Usage,
    UsageUpdated,
    run,
)
from coding_agent_cli.events import Event

FAKE = Path(__file__).parent / "fixtures" / "fake_cli"


class _Parser:
    def __init__(self, fail: bool = False, mode: str = "") -> None:
        self.fail = fail
        self.mode = mode
        self.started = False
        self.read_back: Mapping[Path, bytes] = {}

    def feed_json(self, obj: dict[str, Any]) -> Iterable[Event]:
        if self.fail:
            raise ValueError("parser drift")
        return (MessageStarted(), TextDelta(text=obj["text"]))

    def feed_text(self, line: str, *, stream: Literal["stdout", "stderr"]) -> Iterable[Event]:
        if self.fail:
            raise ValueError("parser drift")
        if stream == "stderr":
            return ()
        if self.mode == "two_messages":
            if line == "first":
                return (MessageStarted(), TextDelta(text="first"))
            if line == "empty":
                return (MessageStarted(),)
        if self.mode == "open_message":
            return (MessageStarted(entity_id="open-1"), TextDelta(text=line))
        if self.mode == "completed_message":
            return (MessageStarted(entity_id="done-1"), TextDelta(text=line), MessageCompleted(entity_id="done-1"))
        if self.mode == "generator_failure":

            def partial_then_fail() -> Iterable[Event]:
                yield MessageStarted()
                yield TextDelta(text="partial")
                raise ValueError("iterator drift")

            return partial_then_fail()
        if self.mode == "run_completed":
            return (RunCompleted(result=Result(outcome=Outcome.SUCCESS)),)
        events: list[Event] = []
        if not self.started:
            events.append(MessageStarted())
            self.started = True
        events.append(TextDelta(text=line))
        return events

    def finish(self, read_back: Mapping[Path, bytes]) -> Facts:
        self.read_back = read_back
        return Facts(session_id="toy")


class _Driver(CliDriver):
    name = "toy"
    executable = sys.executable

    def __init__(self) -> None:
        self.tmp_paths: list[Path] = []
        self.fail_parser = False
        self.request_error = False
        self.parsers: list[_Parser] = []

    def launch(self, req: Request, exe: Path, tmp: Path) -> Launch:
        self.tmp_paths.append(tmp)
        if self.request_error:
            raise RequestError(ErrorCode.INVALID_PROMPT, "bad prompt")
        if req.env.get("TEST_MODE") == "read_back":
            path = tmp / "recorded.pid"
            self.tmp_paths.append(tmp)
            return Launch(argv=(str(exe), str(FAKE / "stubborn_descendant.py"), str(path)), read_back=(path,))
        script = req.args[0]
        return Launch(argv=(str(exe), str(FAKE / script), *req.args[1:]))

    def parser(self, req: Request) -> Parser:
        parser = _Parser(self.fail_parser, req.env.get("TEST_MODE", ""))
        self.parsers.append(parser)
        return parser


def _setup() -> tuple[DriverRegistry, _Driver]:
    driver = _Driver()
    registry = DriverRegistry(builtins=False)
    registry.register("toy", driver)
    return registry, driver


def _req(*args: str, **kwargs: Any) -> Request:
    return Request(driver="toy", prompt="hello", cwd=Path.cwd(), args=args, **kwargs)


@pytest.mark.parametrize("script,args", [("print_then_exit.py", ()), ("many_lines.py", ("2",))])
async def test_driver_success_and_temp_cleanup(script: str, args: tuple[str, ...]) -> None:
    registry, driver = _setup()
    async with asyncio.timeout(1.5):
        result = await run(_req(script, *args), registry=registry)
    assert result.outcome == Outcome.SUCCESS
    assert driver.tmp_paths and all(not path.exists() for path in driver.tmp_paths)


async def test_cancel_keeps_partial_text_and_removes_tmp() -> None:
    registry, driver = _setup()
    cancel = asyncio.Event()
    events: list[Event] = []

    async def on_event(event: Event) -> None:
        events.append(event)
        if isinstance(event, TextDelta):
            cancel.set()

    async with asyncio.timeout(1.5):
        result = await run(_req("sleeper.py"), on_event=on_event, cancel=cancel, registry=registry)
    assert result.outcome == Outcome.CANCELLED and result.text == "tick"
    assert not driver.tmp_paths[-1].exists()


async def test_timeout_and_idle_timeout() -> None:
    registry, _ = _setup()
    async with asyncio.timeout(1.5):
        wall = await run(_req("sleeper.py", timeout_s=0.15), registry=registry)
    async with asyncio.timeout(1.5):
        idle = await run(_req("slow_trickle.py", "0.5", idle_timeout_s=0.15), registry=registry)
    assert wall.error is not None and wall.error.code == ErrorCode.TIMEOUT
    assert idle.error is not None and idle.error.code == ErrorCode.IDLE_TIMEOUT


async def test_request_error_from_launch_and_parser_exception() -> None:
    registry, driver = _setup()
    driver.request_error = True
    async with asyncio.timeout(1.5):
        request_error = await run(_req("print_then_exit.py"), registry=registry)
    assert request_error.outcome == Outcome.REQUEST_FATAL
    assert not driver.tmp_paths[-1].exists()
    driver.request_error = False
    driver.fail_parser = True
    async with asyncio.timeout(1.5):
        parser_error = await run(_req("print_then_exit.py"), registry=registry)
    assert parser_error.outcome == Outcome.AGENT_FATAL
    assert parser_error.error is not None and parser_error.error.code == ErrorCode.PARSER_ERROR


async def test_raw_event_precedes_normalized_events_and_completion_is_last(tmp_path: Path) -> None:
    registry, _ = _setup()
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"lines": ['{"text":"hello"}']}), encoding="utf-8")
    events: list[Event] = []

    async def on_event(event: Event) -> None:
        events.append(event)

    async with asyncio.timeout(1.5):
        result = await run(_req("fake_cli.py", str(config), raw_events=True), on_event=on_event, registry=registry)
    assert result.text == "hello"
    assert isinstance(events[0], RawEvent)
    assert isinstance(events[-1], RunCompleted)
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))


async def test_on_event_exception_removes_temp_and_propagates() -> None:
    registry, driver = _setup()

    async def fail(event: Event) -> None:
        if isinstance(event, TextDelta):
            raise ValueError("callback")

    with pytest.raises(ValueError, match="callback"):
        async with asyncio.timeout(1.5):
            await run(_req("print_then_exit.py"), on_event=fail, registry=registry)
    assert not driver.tmp_paths[-1].exists()


async def test_future_returned_by_callback_is_awaited_and_failure_propagates() -> None:
    registry, driver = _setup()
    loop = asyncio.get_running_loop()

    def on_event(event: Event):
        if not isinstance(event, TextDelta):
            return None
        future: asyncio.Future[None] = loop.create_future()
        loop.call_later(0.02, future.set_exception, ValueError("future callback"))
        return future

    with pytest.raises(ValueError, match="future callback"):
        async with asyncio.timeout(1.5):
            await run(_req("print_then_exit.py"), on_event=on_event, registry=registry)
    assert not driver.tmp_paths[-1].exists()


async def test_empty_last_message_does_not_reuse_previous_text() -> None:
    registry, _ = _setup()
    req = _req("two_messages.py", env={"TEST_MODE": "two_messages"})
    async with asyncio.timeout(1.5):
        result = await run(req, registry=registry)
    assert result.text == ""


@pytest.mark.parametrize(
    ("mode", "expected_entity_ids"),
    [("open_message", ["open-1"]), ("completed_message", ["done-1"])],
)
async def test_open_message_is_completed_at_transport_end(mode: str, expected_entity_ids: list[str]) -> None:
    registry, _ = _setup()
    events: list[Event] = []

    async def on_event(event: Event) -> None:
        events.append(event)

    req = _req("print_then_exit.py", env={"TEST_MODE": mode})
    async with asyncio.timeout(1.5):
        await run(req, on_event=on_event, registry=registry)

    completions = [event for event in events if isinstance(event, MessageCompleted)]
    assert [event.entity_id for event in completions] == expected_entity_ids
    assert isinstance(events[-1], RunCompleted)
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))


async def test_generator_failure_keeps_already_emitted_partial_text() -> None:
    registry, _ = _setup()
    req = _req("print_then_exit.py", env={"TEST_MODE": "generator_failure"})
    async with asyncio.timeout(1.5):
        result = await run(req, registry=registry)
    assert result.outcome == Outcome.AGENT_FATAL
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR
    assert result.text == "partial"


async def test_stubborn_descendant_cleanup_preserves_read_back_for_finish() -> None:
    registry, driver = _setup()
    req = _req("unused.py", env={"TEST_MODE": "read_back"})
    async with asyncio.timeout(4):
        result = await run(req, registry=registry)
    assert result.outcome == Outcome.SUCCESS
    assert driver.parsers[-1].read_back
    assert next(iter(driver.parsers[-1].read_back.values())).isdigit()
    assert result.warnings == ()


async def test_parser_cannot_emit_run_completed() -> None:
    registry, _ = _setup()
    events: list[Event] = []

    async def on_event(event: Event) -> None:
        events.append(event)

    req = _req("print_then_exit.py", env={"TEST_MODE": "run_completed"})
    async with asyncio.timeout(1.5):
        result = await run(req, on_event=on_event, registry=registry)
    completions = [event for event in events if isinstance(event, RunCompleted)]
    assert len(completions) == 1 and events[-1] is completions[0]
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR


async def test_temp_removal_error_adds_cleanup_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    registry, driver = _setup()

    def fail_removal(path, ignore_errors=False, *, onexc=None):
        if onexc is not None:
            onexc(lambda: None, str(path), PermissionError("simulated removal failure"))

    monkeypatch.setattr("coding_agent_cli.driver.shutil.rmtree", fail_removal)
    async with asyncio.timeout(1.5):
        result = await run(_req("print_then_exit.py"), registry=registry)
    monkeypatch.undo()
    shutil.rmtree(driver.tmp_paths[-1], ignore_errors=True)
    assert any(warning.code == ErrorCode.CLEANUP_INCOMPLETE for warning in result.warnings)


async def test_on_event_raising_parser_failure_propagates_not_classified() -> None:
    from coding_agent_cli._transport import ParserFailure

    registry, driver = _setup()

    async def fail(event: Event) -> None:
        if isinstance(event, TextDelta):
            raise ParserFailure("caller")

    with pytest.raises(ParserFailure, match="caller"):
        async with asyncio.timeout(1.5):
            await run(_req("print_then_exit.py"), on_event=fail, registry=registry)
    assert not driver.tmp_paths[-1].exists()


class _PartialThenFailMapping(Mapping[Path, bytes]):
    """Yield a replacement for one path, then raise on the lookup of a later path."""

    def __init__(self, first: Path) -> None:
        self.first = first
        self.second = first.with_name("later.jsonl")

    def __iter__(self) -> Iterator[Path]:
        yield self.first
        yield self.second

    def __len__(self) -> int:
        return 2

    def __getitem__(self, key: Path) -> bytes:
        if key == self.first:
            return b"replaced"
        raise OSError("later lookup drift")


class _HookParser(_Parser):
    def __init__(
        self, events: tuple[Event, ...], facts: Facts, fail_finish: bool = False, fail_feed: bool = False
    ) -> None:
        super().__init__()
        self.events = events
        self.facts = facts
        self.fail_finish = fail_finish
        self.fail_feed = fail_feed
        self.finished = False

    def feed_text(self, line: str, *, stream: Literal["stdout", "stderr"]) -> Iterable[Event]:
        if stream != "stdout":
            return ()
        if self.fail_feed:

            def partial_then_fail() -> Iterable[Event]:
                yield from self.events
                raise ValueError("feed drift")

            return partial_then_fail()
        return self.events

    def finish(self, read_back: Mapping[Path, bytes]) -> Facts:
        self.finished = True
        self.read_back = read_back
        if self.fail_finish:
            raise ValueError("finish drift")
        return self.facts


class _HookDriver(_Driver):
    def __init__(self) -> None:
        super().__init__()
        self.hook_calls: list[tuple[Request, str | None]] = []
        self.hook_result: Mapping[Path, bytes] = {}
        self.hook_result_for_tmp: Callable[[Path], Mapping[Path, bytes]] | None = None
        self.hook_error: Exception | None = None
        self.events: tuple[Event, ...] = (MessageStarted(), TextDelta(text="hi"))
        self.facts = Facts()
        self.missing_executable = False
        self.fail_finish = False
        self.fail_feed = False
        self.hook_parsers: list[_HookParser] = []

    def launch(self, req: Request, exe: Path, tmp: Path) -> Launch:
        launch = super().launch(req, exe, tmp)
        if self.missing_executable:
            return Launch(argv=(str(tmp / "missing-cli"),))
        return launch

    def parser(self, req: Request) -> Parser:
        parser = _HookParser(self.events, self.facts, self.fail_finish, self.fail_feed)
        self.parsers.append(parser)
        self.hook_parsers.append(parser)
        return parser

    def _post_exit_read_back(self, req: Request, session_id: str | None) -> Mapping[Path, bytes]:
        self.hook_calls.append((req, session_id))
        if self.hook_error is not None:
            raise self.hook_error
        if self.hook_result_for_tmp is not None:
            return self.hook_result_for_tmp(self.tmp_paths[-1])
        return self.hook_result


def _hook_setup() -> tuple[DriverRegistry, _HookDriver]:
    driver = _HookDriver()
    registry = DriverRegistry(builtins=False)
    registry.register("toy", driver)
    return registry, driver


async def _run_collect(registry: DriverRegistry, req: Request) -> tuple[Result, list[Event]]:
    events: list[Event] = []

    async def on_event(event: Event) -> None:
        events.append(event)

    async with asyncio.timeout(1.5):
        result = await run(req, on_event=on_event, registry=registry)
    return result, events


async def test_post_exit_hook_gets_last_session_id() -> None:
    registry, driver = _hook_setup()
    driver.events = (*driver.events, SessionIdentified(session_id="s1"), SessionIdentified(session_id="s2"))
    await _run_collect(registry, _req("print_then_exit.py"))
    assert [session_id for _, session_id in driver.hook_calls] == ["s2"]


async def test_post_exit_hook_falls_back_to_request_session_id() -> None:
    registry, driver = _hook_setup()
    await _run_collect(registry, _req("print_then_exit.py", session_id="resume-1"))
    assert [session_id for _, session_id in driver.hook_calls] == ["resume-1"]


async def test_post_exit_hook_bytes_merge_with_launch_read_back() -> None:
    registry, driver = _hook_setup()
    extra = Path("/hook/extra.jsonl")
    driver.hook_result = {extra: b"hooked"}
    async with asyncio.timeout(4):
        result = await run(_req("unused.py", env={"TEST_MODE": "read_back"}), registry=registry)
    assert result.outcome == Outcome.SUCCESS
    seen = driver.parsers[-1].read_back
    assert seen[extra] == b"hooked"
    assert any(path != extra and data.isdigit() for path, data in seen.items())


async def test_partial_hook_mapping_does_not_change_launch_read_back() -> None:
    registry, driver = _hook_setup()
    driver.hook_result_for_tmp = lambda tmp: _PartialThenFailMapping(tmp / "recorded.pid")
    async with asyncio.timeout(4):
        result = await run(_req("unused.py", env={"TEST_MODE": "read_back"}), registry=registry)
    assert driver.hook_parsers[-1].finished
    seen = driver.hook_parsers[-1].read_back
    assert next(iter(seen.values())).isdigit()
    assert all(data != b"replaced" for data in seen.values())
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR
    assert "OSError: later lookup drift" in result.error.message


async def test_post_exit_hook_is_skipped_after_spawn_failure() -> None:
    registry, driver = _hook_setup()
    driver.missing_executable = True
    result, _ = await _run_collect(registry, _req("print_then_exit.py"))
    assert result.error is not None and result.error.code == ErrorCode.MISSING_CLI
    assert driver.hook_calls == []
    assert not driver.tmp_paths[-1].exists()


async def test_post_exit_hook_exception_gives_parser_error_and_keeps_finish_facts() -> None:
    registry, driver = _hook_setup()
    driver.hook_error = OSError("read-back drift")
    driver.facts = Facts(session_id="finish-session", usage=Usage(input=10, output=20))
    result, _ = await _run_collect(registry, _req("print_then_exit.py"))
    assert driver.hook_parsers[-1].finished
    assert result.outcome == Outcome.AGENT_FATAL
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR
    assert "OSError: read-back drift" in result.error.message
    assert result.session_id == "finish-session"
    assert result.usage == Usage(input=10, output=20)
    assert not driver.tmp_paths[-1].exists()


async def test_finish_exception_and_hook_exception_are_both_reported() -> None:
    registry, driver = _hook_setup()
    driver.hook_error = OSError("read-back drift")
    driver.fail_finish = True
    result, _ = await _run_collect(registry, _req("print_then_exit.py"))
    assert driver.hook_parsers[-1].finished
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR
    assert "ValueError: finish drift; post-exit read-back: OSError: read-back drift" in result.error.message


async def test_mid_stream_parser_error_and_hook_exception_are_both_reported() -> None:
    registry, driver = _hook_setup()
    driver.hook_error = OSError("read-back drift")
    driver.fail_feed = True
    result, _ = await _run_collect(registry, _req("print_then_exit.py"))
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR
    assert "ValueError: feed drift; post-exit read-back: OSError: read-back drift" in result.error.message


async def test_final_usage_update_follows_parser_events_and_precedes_run_completed() -> None:
    registry, driver = _hook_setup()
    early = Usage(input=1, output=2)
    final = Usage(input=10, output=20, context_used=30)
    driver.events = (*driver.events, UsageUpdated(usage=early))
    driver.facts = Facts(usage=final)
    result, events = await _run_collect(registry, _req("print_then_exit.py"))
    updates = [event for event in events if isinstance(event, UsageUpdated)]
    assert [event.usage for event in updates] == [early, final]
    assert isinstance(events[-1], RunCompleted) and events[-2] is updates[-1]
    assert isinstance(events[-3], MessageCompleted)
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))
    assert result.usage == final


async def test_final_usage_update_is_sent_when_no_earlier_update_exists() -> None:
    registry, driver = _hook_setup()
    final = Usage(input=10)
    driver.facts = Facts(usage=final)
    _, events = await _run_collect(registry, _req("print_then_exit.py"))
    assert [event.usage for event in events if isinstance(event, UsageUpdated)] == [final]


async def test_no_extra_usage_update_when_usage_equals_last_sent() -> None:
    registry, driver = _hook_setup()
    usage = Usage(input=10, output=20)
    driver.events = (*driver.events, UsageUpdated(usage=usage))
    driver.facts = Facts(usage=usage)
    _, events = await _run_collect(registry, _req("print_then_exit.py"))
    assert [event.usage for event in events if isinstance(event, UsageUpdated)] == [usage]


async def test_no_usage_update_when_facts_usage_is_empty() -> None:
    registry, driver = _hook_setup()
    driver.events = (*driver.events, UsageUpdated(usage=Usage(input=5)))
    driver.facts = Facts()
    _, events = await _run_collect(registry, _req("print_then_exit.py"))
    assert [event.usage for event in events if isinstance(event, UsageUpdated)] == [Usage(input=5)]
    driver.events = (MessageStarted(), TextDelta(text="hi"))
    _, events = await _run_collect(registry, _req("print_then_exit.py"))
    assert not any(isinstance(event, UsageUpdated) for event in events)


async def test_final_usage_update_is_sent_after_parser_error() -> None:
    registry, driver = _hook_setup()
    early = Usage(input=1)
    final = Usage(input=10, output=20)
    driver.fail_feed = True
    driver.events = (*driver.events, UsageUpdated(usage=early))
    driver.facts = Facts(usage=final)
    result, events = await _run_collect(registry, _req("print_then_exit.py"))
    assert result.error is not None and result.error.code == ErrorCode.PARSER_ERROR
    assert "ValueError: feed drift" in result.error.message
    assert result.usage == final
    updates = [event for event in events if isinstance(event, UsageUpdated)]
    assert [event.usage for event in updates] == [early, final]
    assert isinstance(events[-1], RunCompleted) and events[-2] is updates[-1]
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))
