from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from coding_agent_cli._classify import RunFacts, classify
from coding_agent_cli._drivers.claude import ClaudeDriver
from coding_agent_cli.driver import RequestError
from coding_agent_cli.events import (
    FileChanged,
    MessageCompleted,
    MessageStarted,
    ReasoningDelta,
    SessionIdentified,
    TextDelta,
    ToolCompleted,
    ToolStarted,
    UsageUpdated,
)
from coding_agent_cli.types import ErrorCode, Outcome, Request
from tests.launchers import install_launcher
from tests.replay import FIXTURES, replay, replay_truncated

_PERMISSION_FLAGS = (
    "--dangerously-skip-permissions",
    "--permission-mode",
    "--allowedTools",
    "--allowed-tools",
    "--disallowedTools",
    "--disallowed-tools",
)


def _make_request(tmp_path: Path, **overrides: object) -> Request:
    defaults: dict[str, object] = {
        "driver": "claude",
        "prompt": "hello",
        "cwd": tmp_path,
    }
    defaults.update(overrides)
    return Request(**defaults)  # type: ignore[arg-type]


def test_launch_includes_verbose_and_stdin_prompt(tmp_path: Path) -> None:
    driver = ClaudeDriver()
    req = _make_request(tmp_path, prompt="ping")
    launch = driver.launch(req, Path("/usr/bin/claude"), tmp_path)

    assert launch.argv == (
        str(Path("/usr/bin/claude")),
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
    )
    assert launch.stdin == b"ping"
    assert "ping" not in launch.argv


def test_launch_portable_flags_and_resume(tmp_path: Path) -> None:
    driver = ClaudeDriver()
    req = _make_request(
        tmp_path,
        session_id="sess-123",
        model="haiku",
        reasoning="low",
        system_prompt="be brief",
        args=("--max-turns", "2"),
    )
    launch = driver.launch(req, Path("/usr/bin/claude"), tmp_path)

    assert launch.argv == (
        str(Path("/usr/bin/claude")),
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--resume",
        "sess-123",
        "--model",
        "haiku",
        "--effort",
        "low",
        "--system-prompt",
        "be brief",
        "--max-turns",
        "2",
    )


@pytest.mark.parametrize(
    "owned_arg",
    [
        "-p",
        "--print",
        "--output-format",
        "--output-format=text",
        "--verbose",
        "--include-partial-messages",
        "--resume",
        "--resume=abc",
    ],
)
def test_launch_rejects_owned_transport_flags(tmp_path: Path, owned_arg: str) -> None:
    driver = ClaudeDriver()
    req = _make_request(tmp_path, args=(owned_arg,))

    with pytest.raises(RequestError) as exc_info:
        driver.launch(req, Path("/usr/bin/claude"), tmp_path)

    assert exc_info.value.code == ErrorCode.INVALID_ARGS


@pytest.mark.parametrize(
    ("field", "value", "flag"),
    [
        ("model", "haiku", "--model"),
        ("model", "haiku", "--model=sonnet"),
        ("reasoning", "low", "--effort"),
        ("reasoning", "low", "--effort=high"),
        ("system_prompt", "sys", "--system-prompt"),
        ("system_prompt", "sys", "--system-prompt=other"),
    ],
)
def test_launch_rejects_portable_flag_conflicts(tmp_path: Path, field: str, value: str, flag: str) -> None:
    driver = ClaudeDriver()
    req = _make_request(tmp_path, **{field: value, "args": (flag,)})

    with pytest.raises(RequestError) as exc_info:
        driver.launch(req, Path("/usr/bin/claude"), tmp_path)

    assert exc_info.value.code == ErrorCode.INVALID_ARGS


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"session_id": "s1", "model": "haiku", "reasoning": "high", "system_prompt": "sys"},
        {"args": ("--max-turns", "3")},
    ],
)
def test_launch_never_adds_permission_flags(tmp_path: Path, kwargs: dict[str, object]) -> None:
    driver = ClaudeDriver()
    req = _make_request(tmp_path, **kwargs)
    launch = driver.launch(req, Path("/usr/bin/claude"), tmp_path)

    for token in launch.argv:
        flag = token.split("=", 1)[0]
        assert flag not in _PERMISSION_FLAGS


def test_parser_messages_and_text_dedup(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    events = []
    records = [
        {"type": "system", "subtype": "init", "session_id": "s-1", "model": "claude-haiku-5-5"},
        {
            "type": "stream_event",
            "session_id": "s-1",
            "event": {"type": "message_start", "message": {"id": "msg-1", "model": "claude-haiku-5-5"}},
        },
        {
            "type": "stream_event",
            "session_id": "s-1",
            "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        },
        {
            "type": "stream_event",
            "session_id": "s-1",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hel"}},
        },
        {
            "type": "stream_event",
            "session_id": "s-1",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "lo"}},
        },
        {
            "type": "assistant",
            "session_id": "s-1",
            "message": {"id": "msg-1", "model": "claude-haiku-5-5", "content": [{"type": "text", "text": "Hello"}]},
        },
        {"type": "stream_event", "session_id": "s-1", "event": {"type": "message_stop"}},
    ]
    for record in records:
        events.extend(parser.feed_json(record))

    assert [type(e) for e in events] == [
        SessionIdentified,
        MessageStarted,
        TextDelta,
        TextDelta,
        MessageCompleted,
    ]
    text_events = [e for e in events if isinstance(e, TextDelta)]
    assert "".join(e.text for e in text_events) == "Hello"
    assert all(e.entity_id == "msg-1" for e in events[1:])

    # Unstreamed assistant message still emits MessageStarted, TextDelta, MessageCompleted.
    unstreamed = list(
        parser.feed_json(
            {
                "type": "assistant",
                "session_id": "s-1",
                "message": {"id": "msg-2", "content": [{"type": "text", "text": "World"}]},
            }
        )
    )
    assert [type(e) for e in unstreamed] == [MessageStarted, TextDelta, MessageCompleted]
    assert isinstance(unstreamed[1], TextDelta) and unstreamed[1].text == "World"


def test_parser_reasoning_deltas_and_dedup(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    events = []
    for record in [
        {
            "type": "stream_event",
            "event": {"type": "message_start", "message": {"id": "msg-r1"}},
        },
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "thinking_delta", "thinking": "Step 1"},
            },
        },
        {
            "type": "assistant",
            "message": {"id": "msg-r1", "content": [{"type": "thinking", "thinking": "Step 1"}]},
        },
        {"type": "stream_event", "event": {"type": "message_stop"}},
    ]:
        events.extend(parser.feed_json(record))

    reasoning = [e for e in events if isinstance(e, ReasoningDelta)]
    assert len(reasoning) == 1
    assert reasoning[0].text == "Step 1"
    assert reasoning[0].entity_id == "msg-r1"


def test_parser_bash_as_command_and_tool_result(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    events = []
    for record in [
        {"type": "stream_event", "event": {"type": "message_start", "message": {"id": "msg-t1"}}},
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "tool_use", "id": "tu-1", "name": "Bash", "input": {}},
            },
        },
        {
            "type": "assistant",
            "message": {
                "id": "msg-t1",
                "content": [{"type": "tool_use", "id": "tu-1", "name": "Bash", "input": {"command": "ls"}}],
            },
        },
        {"type": "stream_event", "event": {"type": "message_stop"}},
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "tu-1", "content": "a.py\n", "is_error": False}],
            },
        },
        {
            "type": "assistant",
            "message": {
                "id": "msg-t2",
                "content": [{"type": "tool_use", "id": "tu-2", "name": "Bash", "input": {"command": "false"}}],
            },
        },
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "tu-2", "content": "boom", "is_error": True}],
            },
        },
    ]:
        events.extend(parser.feed_json(record))

    started = [e for e in events if isinstance(e, ToolStarted)]
    completed = [e for e in events if isinstance(e, ToolCompleted)]
    assert started == [
        ToolStarted(tool="Bash", activity="command", input={"command": "ls"}, entity_id="tu-1"),
        ToolStarted(tool="Bash", activity="command", input={"command": "false"}, entity_id="tu-2"),
    ]
    assert completed == [
        ToolCompleted(tool="Bash", status="completed", output="a.py\n", entity_id="tu-1"),
        ToolCompleted(tool="Bash", status="error", output="boom", entity_id="tu-2"),
    ]


@pytest.mark.parametrize(
    ("tool_name", "tool_input", "is_error", "expected_path"),
    [
        ("Edit", {"file_path": "/work/a.py"}, False, "/work/a.py"),
        ("Write", {"file_path": "/work/b.py"}, False, "/work/b.py"),
        ("MultiEdit", {"file_path": "/work/c.py"}, False, "/work/c.py"),
        ("NotebookEdit", {"notebook_path": "/work/d.ipynb"}, False, "/work/d.ipynb"),
        ("Edit", {"file_path": "/work/e.py"}, True, None),
        ("Read", {"file_path": "/work/f.py"}, False, None),
    ],
)
def test_parser_inferred_file_changed(
    tmp_path: Path,
    tool_name: str,
    tool_input: dict[str, str],
    is_error: bool,
    expected_path: str | None,
) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    events = []
    events.extend(
        parser.feed_json(
            {
                "type": "assistant",
                "message": {
                    "id": "msg-f1",
                    "content": [{"type": "tool_use", "id": "tu-f1", "name": tool_name, "input": tool_input}],
                },
            }
        )
    )
    events.extend(
        parser.feed_json(
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "tu-f1", "content": "ok", "is_error": is_error}],
                },
            }
        )
    )

    file_events = [e for e in events if isinstance(e, FileChanged)]
    if expected_path is None:
        assert file_events == []
    else:
        assert len(file_events) == 1
        assert file_events[0].path == expected_path
        assert file_events[0].evidence == "inferred"
        assert file_events[0].entity_id == "tu-f1"


def test_parser_usage_snapshots(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    events = []
    events.extend(
        parser.feed_json(
            {
                "type": "stream_event",
                "event": {
                    "type": "message_start",
                    "message": {
                        "id": "msg-u1",
                        "usage": {
                            "input_tokens": 100,
                            "cache_creation_input_tokens": 200,
                            "cache_read_input_tokens": 50,
                            "output_tokens": 10,
                        },
                    },
                },
            }
        )
    )
    events.extend(
        parser.feed_json(
            {
                "type": "stream_event",
                "event": {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {
                        "input_tokens": 100,
                        "cache_creation_input_tokens": 200,
                        "cache_read_input_tokens": 50,
                        "output_tokens": 25,
                    },
                },
            }
        )
    )
    usage_events = [e for e in events if isinstance(e, UsageUpdated)]
    assert len(usage_events) == 2
    last = usage_events[-1].usage
    assert last.input == 350
    assert last.output == 25
    assert last.cache_write == 200
    assert last.cache_read == 50
    assert last.context_used == 375


def _claude_scenarios() -> list[tuple[str, str]]:
    claude_dir = FIXTURES / "claude"
    scenarios: list[tuple[str, str]] = []
    for version_dir in sorted(claude_dir.iterdir()):
        if not version_dir.is_dir():
            continue
        for meta_path in sorted(version_dir.glob("*.meta.json")):
            scenario = meta_path.name.removesuffix(".meta.json")
            scenarios.append((version_dir.name, scenario))
    return scenarios


@pytest.mark.parametrize(("version", "scenario"), _claude_scenarios())
def test_replay_recorded_claude_scenarios(tmp_path: Path, version: str, scenario: str) -> None:
    meta = json.loads((FIXTURES / "claude" / version / f"{scenario}.meta.json").read_text(encoding="utf-8"))
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    events, result = replay(parser, "claude", version, scenario)

    assert result.outcome.value == meta["outcome"]
    actual_code = result.error.code.value if result.error is not None else None
    assert actual_code == meta["code"]
    assert result.returncode == meta["returncode"]

    if result.outcome == Outcome.SUCCESS:
        started_ids = {e.entity_id for e in events if isinstance(e, ToolStarted)}
        completed_ids = {e.entity_id for e in events if isinstance(e, ToolCompleted)}
        assert started_ids <= completed_ids


def test_partial_text_on_truncation(tmp_path: Path) -> None:
    version = "2.1.296"
    for scenario in ("plain", "edit", "shell", "reasoning", "resume", "cancel", "budget"):
        full_events, _ = replay(ClaudeDriver().parser(_make_request(tmp_path)), "claude", version, scenario)
        total_deltas = sum(1 for e in full_events if isinstance(e, TextDelta))
        assert total_deltas >= 1
        for cut in range(1, total_deltas + 1):
            events, result = replay_truncated(
                ClaudeDriver().parser(_make_request(tmp_path)),
                "claude",
                version,
                scenario,
                after_text_deltas=cut,
            )
            emitted_text = "".join(e.text for e in events if isinstance(e, TextDelta))
            assert emitted_text != ""
            assert result.text == emitted_text


def test_error_max_turns_as_limit_reached(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    _, result = replay(parser, "claude", "2.1.296", "max_turns")

    assert result.outcome == Outcome.LIMIT_REACHED
    assert result.error is not None
    assert result.error.code == ErrorCode.MAX_TURNS


def test_facts_from_result_record(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    _, result = replay(parser, "claude", "2.1.296", "edit")

    assert result.outcome == Outcome.SUCCESS
    assert result.session_id == "00000000-0000-4000-8000-000000000030"
    assert result.model == "claude-haiku-5-5"
    assert result.cost_usd == pytest.approx(0.00218717)
    assert result.num_turns == 3
    assert result.stop_reason == "end_turn"
    assert result.usage.context_window == 200000
    assert result.usage.output == 605


@pytest.mark.parametrize(
    ("status", "expected_outcome", "expected_code"),
    [
        (401, Outcome.AGENT_FATAL, ErrorCode.AUTH),
        (403, Outcome.AGENT_FATAL, ErrorCode.AUTH),
        (429, Outcome.RETRYABLE, ErrorCode.SERVICE_ERROR),
        (503, Outcome.RETRYABLE, ErrorCode.SERVICE_ERROR),
    ],
)
def test_api_error_status_mapping(
    tmp_path: Path,
    status: int,
    expected_outcome: Outcome,
    expected_code: ErrorCode,
) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    parser.feed_json(
        {
            "type": "result",
            "is_error": True,
            "subtype": "success",
            "api_error_status": status,
            "result": f"API error {status}",
        }
    )
    facts = parser.finish({})
    result = classify(RunFacts(returncode=1), facts, text="")

    assert result.outcome == expected_outcome
    assert result.error is not None
    assert result.error.code == expected_code


async def test_claude_driver_end_to_end_with_fake_cli(tmp_path: Path) -> None:
    script = tmp_path / "fake_claude.py"
    lines = [
        {"type": "system", "subtype": "init", "session_id": "s-e2e", "model": "haiku"},
        {"type": "stream_event", "event": {"type": "message_start", "message": {"id": "m1"}}},
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "OK"}},
        },
        {"type": "stream_event", "event": {"type": "message_stop"}},
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "total_cost_usd": 0.01,
            "num_turns": 1,
            "stop_reason": "end_turn",
            "result": "OK",
        },
    ]
    script.write_text(
        "import sys\n_ = sys.stdin.read()\n" + "\n".join(f"print({json.dumps(item)!r})" for item in lines) + "\n",
        encoding="utf-8",
    )
    wrapper = install_launcher(tmp_path, "claude", script)

    req = _make_request(tmp_path, executable=str(wrapper))
    async with asyncio.timeout(10):
        result = await ClaudeDriver().run(req)

    assert result.outcome == Outcome.SUCCESS
    assert result.text == "OK"
    assert result.session_id == "s-e2e"
    assert result.cost_usd == pytest.approx(0.01)
    assert result.num_turns == 1
    assert result.stop_reason == "end_turn"


def test_parser_dedups_each_text_block_in_one_message(tmp_path: Path) -> None:
    parser = ClaudeDriver().parser(_make_request(tmp_path))

    def stream(event: dict[str, object]) -> dict[str, object]:
        return {"type": "stream_event", "session_id": "s-1", "event": event}

    def assistant(text: str) -> dict[str, object]:
        return {
            "type": "assistant",
            "session_id": "s-1",
            "message": {"id": "msg-1", "content": [{"type": "text", "text": text}]},
        }

    records = [
        stream({"type": "message_start", "message": {"id": "msg-1"}}),
        stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "A"}}),
        assistant("A"),
        stream({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "B"}}),
        assistant("B"),
    ]
    events = [event for record in records for event in parser.feed_json(record)]

    assert [e.text for e in events if isinstance(e, TextDelta)] == ["A", "B"]


def _stream(event: dict[str, object]) -> dict[str, object]:
    return {"type": "stream_event", "session_id": "s-1", "event": event}


def _tool_block_records(chunks: list[str], *, index: int = 0, tool_id: str = "tool-1") -> list[dict[str, object]]:
    start = {"type": "tool_use", "id": tool_id, "name": "Write", "input": {}}
    records = [_stream({"type": "content_block_start", "index": index, "content_block": start})]
    for chunk in chunks:
        delta = {"type": "input_json_delta", "partial_json": chunk}
        records.append(_stream({"type": "content_block_delta", "index": index, "delta": delta}))
    return records


def _stop(index: int = 0) -> dict[str, object]:
    return _stream({"type": "content_block_stop", "index": index})


def _assistant_tool(tool_input: dict[str, object], tool_id: str = "tool-1") -> dict[str, object]:
    block = {"type": "tool_use", "id": tool_id, "name": "Write", "input": tool_input}
    return {"type": "assistant", "session_id": "s-1", "message": {"id": "msg-1", "content": [block]}}


def _feed(tmp_path: Path, records: list[dict[str, object]]) -> list[object]:
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    return [event for record in records for event in parser.feed_json(record)]


def _message_start() -> dict[str, object]:
    return _stream({"type": "message_start", "message": {"id": "msg-1"}})


def test_parser_tool_started_emitted_at_content_block_stop_before_assistant(tmp_path: Path) -> None:
    records = [
        _message_start(),
        *_tool_block_records(["", '{"file_path": "a.txt", ', '"content": "hi"}']),
        _stop(),
        _assistant_tool({"file_path": "a.txt", "content": "hi"}),
    ]
    parser = ClaudeDriver().parser(_make_request(tmp_path))
    started_at: list[int] = []
    for position, record in enumerate(records):
        started_at.extend(position for e in parser.feed_json(record) if isinstance(e, ToolStarted))

    assert started_at == [records.index(_stop())]
    events = _feed(tmp_path, records)
    started = [e for e in events if isinstance(e, ToolStarted)]
    assert len(started) == 1
    assert started[0].tool == "Write"
    assert started[0].entity_id == "tool-1"
    assert started[0].input == {"file_path": "a.txt", "content": "hi"}


def test_parser_tool_started_not_duplicated_when_assistant_precedes_stop(tmp_path: Path) -> None:
    records = [
        _message_start(),
        *_tool_block_records(['{"file_path": "a.txt"}']),
        _assistant_tool({"file_path": "a.txt"}),
        _stop(),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert len(started) == 1
    assert started[0].input == {"file_path": "a.txt"}


def test_parser_malformed_tool_json_falls_back_to_assistant_start(tmp_path: Path) -> None:
    records = [
        _message_start(),
        *_tool_block_records(['{"file_path": "a.tx']),
        _stop(),
        _assistant_tool({"file_path": "a.txt"}),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert len(started) == 1
    assert started[0].input == {"file_path": "a.txt"}


def test_parser_missing_content_block_stop_falls_back_to_assistant_start(tmp_path: Path) -> None:
    records = [
        _message_start(),
        *_tool_block_records(['{"file_path": "a.txt"}']),
        _assistant_tool({"file_path": "a.txt"}),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert len(started) == 1
    assert started[0].input == {"file_path": "a.txt"}


def test_parser_resets_tool_accumulation_per_message(tmp_path: Path) -> None:
    text_start = {"type": "text", "text": ""}
    records = [
        _message_start(),
        *_tool_block_records(['{"file_path": "a.txt"}'], index=1),
        _message_start(),
        _stream({"type": "content_block_start", "index": 1, "content_block": text_start}),
        _stop(1),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert started == []


def test_parser_two_tools_in_one_assistant_record_between_stops(tmp_path: Path) -> None:
    blocks = [
        {"type": "tool_use", "id": "tool-1", "name": "Write", "input": {"file_path": "a.txt"}},
        {"type": "tool_use", "id": "tool-2", "name": "Write", "input": {"file_path": "b.txt"}},
    ]
    assistant = {"type": "assistant", "session_id": "s-1", "message": {"id": "msg-1", "content": blocks}}
    records = [
        _message_start(),
        *_tool_block_records(['{"file_path": "a.txt"}'], index=0, tool_id="tool-1"),
        *_tool_block_records(['{"file_path": "b.txt"}'], index=1, tool_id="tool-2"),
        _stop(0),
        assistant,
        _stop(1),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert sorted((e.entity_id, e.input["file_path"]) for e in started) == [("tool-1", "a.txt"), ("tool-2", "b.txt")]


def test_parser_parallel_tool_blocks_with_interleaved_text_and_out_of_order_stops(tmp_path: Path) -> None:
    text_start = {"type": "text", "text": ""}
    text_delta = {"type": "text_delta", "text": "hi"}
    records = [
        _message_start(),
        _stream({"type": "content_block_start", "index": 0, "content_block": text_start}),
        *_tool_block_records(['{"file_path": "a.', 'txt"}'], index=1, tool_id="tool-1"),
        _stream({"type": "content_block_delta", "index": 0, "delta": text_delta}),
        *_tool_block_records(['{"file_path": "b.txt"}'], index=2, tool_id="tool-2"),
        _stop(2),
        _stop(0),
        _stop(1),
        _assistant_tool({"file_path": "a.txt"}, "tool-1"),
        _assistant_tool({"file_path": "b.txt"}, "tool-2"),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert [(e.entity_id, e.input["file_path"]) for e in started] == [("tool-2", "b.txt"), ("tool-1", "a.txt")]


def test_parser_deeply_nested_tool_json_falls_back_to_assistant_start(tmp_path: Path) -> None:
    records = [
        _message_start(),
        *_tool_block_records(["[" * 100_000]),
        _stop(),
        _assistant_tool({"file_path": "a.txt"}),
    ]
    started = [e for e in _feed(tmp_path, records) if isinstance(e, ToolStarted)]

    assert [e.input for e in started] == [{"file_path": "a.txt"}]


@pytest.mark.parametrize("scenario", ["shell", "edit"])
def test_replay_recorded_claude_tool_starts_once_per_id_with_full_input(scenario: str, tmp_path: Path) -> None:
    path = FIXTURES / "claude" / "2.1.296" / f"{scenario}.stdout.jsonl"
    # Recorded streams place the assistant record before content_block_stop, and the scrubbed
    # input_json_delta text differs from the assistant input, so the assistant record is the reference.
    expected: dict[str, object] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record.get("type") == "assistant":
            for block in record["message"]["content"]:
                if block["type"] == "tool_use":
                    expected[block["id"]] = block["input"]

    events, _ = replay(ClaudeDriver().parser(_make_request(tmp_path)), "claude", "2.1.296", scenario)
    started = [e for e in events if isinstance(e, ToolStarted)]
    completed = [e for e in events if isinstance(e, ToolCompleted)]

    assert expected
    assert [e.entity_id for e in started] == list(expected)
    assert {e.entity_id: e.input for e in started} == expected
    for tool in started:
        assert events.index(tool) < events.index(next(c for c in completed if c.entity_id == tool.entity_id))


def test_parser_assistant_only_stream_still_emits_tool_start(tmp_path: Path) -> None:
    started = [e for e in _feed(tmp_path, [_assistant_tool({"file_path": "a.txt"})]) if isinstance(e, ToolStarted)]

    assert [(e.entity_id, e.input) for e in started] == [("tool-1", {"file_path": "a.txt"})]
