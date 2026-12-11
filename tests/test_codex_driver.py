"""Tests for CodexDriver launch policy, parser, and recorded fixture replay."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest

from coding_agent_cli._drivers.codex import CodexDriver, _CodexParser, _read_rollout
from coding_agent_cli.driver import RequestError
from coding_agent_cli.types import ErrorCode, Request, Usage
from tests.launchers import install_launcher

_FORBIDDEN_PERMISSION_FLAGS = (
    "--dangerously-bypass-approvals-and-sandbox",
    "--full-auto",
    "-s",
    "--sandbox",
    "-a",
    "--ask-for-approval",
)


def _req(tmp_path: Path, **overrides: object) -> Request:
    defaults: dict[str, object] = {
        "driver": "codex",
        "prompt": "hello",
        "cwd": tmp_path,
    }
    defaults.update(overrides)
    return Request(**defaults)  # type: ignore[arg-type]


def test_launch_plain_argv_and_stdin(tmp_path: Path) -> None:
    driver = CodexDriver()
    launch = driver.launch(_req(tmp_path), Path("/usr/bin/codex"), tmp_path)
    assert launch.argv == (str(Path("/usr/bin/codex")), "exec", "--json", "-")
    assert launch.stdin == b"hello"
    assert launch.read_back == ()


def test_launch_resume_placement(tmp_path: Path) -> None:
    driver = CodexDriver()
    launch = driver.launch(
        _req(tmp_path, session_id="00000000-0000-4000-8000-000000000001", model="gpt-5", reasoning="low"),
        Path("/usr/bin/codex"),
        tmp_path,
    )
    assert launch.argv == (
        str(Path("/usr/bin/codex")),
        "exec",
        "--json",
        "--model",
        "gpt-5",
        "-c",
        'model_reasoning_effort="low"',
        "resume",
        "00000000-0000-4000-8000-000000000001",
        "-",
    )


def test_launch_resume_keeps_exec_only_args_before_subcommand(tmp_path: Path) -> None:
    driver = CodexDriver()
    launch = driver.launch(
        _req(
            tmp_path,
            session_id="00000000-0000-4000-8000-000000000001",
            args=("--profile", "work", "--sandbox", "read-only"),
        ),
        Path("/usr/bin/codex"),
        tmp_path,
    )
    assert launch.argv[launch.argv.index("resume") :] == ("resume", "00000000-0000-4000-8000-000000000001", "-")
    assert launch.argv.index("--profile") < launch.argv.index("resume")


def test_launch_rejects_system_prompt(tmp_path: Path) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(_req(tmp_path, system_prompt="be brief"), Path("/usr/bin/codex"), tmp_path)
    assert exc_info.value.code == ErrorCode.UNSUPPORTED_OPTION


def test_launch_rejects_owned_json_flag(tmp_path: Path) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(_req(tmp_path, args=("--json",)), Path("/usr/bin/codex"), tmp_path)
    assert exc_info.value.code == ErrorCode.INVALID_ARGS


@pytest.mark.parametrize("cd_args", [("--cd", "/tmp"), ("--cd=/tmp",), ("-C", "/tmp"), ("-C/tmp",)])
def test_launch_rejects_cd_flags(tmp_path: Path, cd_args: tuple[str, ...]) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(_req(tmp_path, args=cd_args), Path("/usr/bin/codex"), tmp_path)
    assert exc_info.value.code == ErrorCode.INVALID_ARGS


@pytest.mark.parametrize(
    "conflict_args",
    [
        ("-c", "model_reasoning_effort=high"),
        ("--config", "model_reasoning_effort=high"),
        ("-c=model_reasoning_effort=high",),
        ("--config=model_reasoning_effort=high",),
    ],
)
def test_launch_rejects_conflicting_reasoning_config(tmp_path: Path, conflict_args: tuple[str, ...]) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(_req(tmp_path, reasoning="low", args=conflict_args), Path("/usr/bin/codex"), tmp_path)
    assert exc_info.value.code == ErrorCode.INVALID_ARGS


def test_launch_accepts_unrelated_c_args_with_reasoning(tmp_path: Path) -> None:
    driver = CodexDriver()
    launch = driver.launch(
        _req(tmp_path, reasoning="low", args=("-c", "foo=bar", "--config", 'sandbox_mode="read-only"')),
        Path("/usr/bin/codex"),
        tmp_path,
    )
    assert launch.argv == (
        str(Path("/usr/bin/codex")),
        "exec",
        "--json",
        "-c",
        'model_reasoning_effort="low"',
        "-c",
        "foo=bar",
        "--config",
        'sandbox_mode="read-only"',
        "-",
    )


def test_launch_attached_reasoning_conflict_and_unrelated_config(tmp_path: Path) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(
            _req(tmp_path, reasoning="low", args=("-cmodel_reasoning_effort=high",)),
            Path("/usr/bin/codex"),
            tmp_path,
        )
    assert exc_info.value.code == ErrorCode.INVALID_ARGS
    launch = driver.launch(
        _req(tmp_path, reasoning="low", args=("-cmodel=custom",)),
        Path("/usr/bin/codex"),
        tmp_path,
    )
    assert "-cmodel=custom" in launch.argv


def test_launch_rejects_conflicting_model_flag(tmp_path: Path) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(_req(tmp_path, model="gpt-5", args=("-m", "other")), Path("/usr/bin/codex"), tmp_path)
    assert exc_info.value.code == ErrorCode.INVALID_ARGS


def test_launch_rejects_attached_model_flag_but_accepts_unrelated_short_option(tmp_path: Path) -> None:
    driver = CodexDriver()
    with pytest.raises(RequestError) as exc_info:
        driver.launch(_req(tmp_path, model="gpt-5", args=("-mother",)), Path("/usr/bin/codex"), tmp_path)
    assert exc_info.value.code == ErrorCode.INVALID_ARGS
    launch = driver.launch(_req(tmp_path, args=("-mystery",)), Path("/usr/bin/codex"), tmp_path)
    assert "-mystery" in launch.argv


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"model": "gpt-5"},
        {"reasoning": "high"},
        {"session_id": "sess-1", "model": "gpt-5", "reasoning": "low"},
    ],
)
def test_launch_never_adds_permission_flags(tmp_path: Path, kwargs: dict[str, object]) -> None:
    driver = CodexDriver()
    launch = driver.launch(_req(tmp_path, **kwargs), Path("/usr/bin/codex"), tmp_path)
    for token in launch.argv:
        flag = token.split("=", 1)[0]
        assert flag not in _FORBIDDEN_PERMISSION_FLAGS
    assert "-o" not in launch.argv
    assert "--output-last-message" not in launch.argv


def test_parser_thread_started_agent_message_and_usage(tmp_path: Path) -> None:
    parser = CodexDriver().parser(_req(tmp_path))
    events = [
        *parser.feed_json({"type": "thread.started", "thread_id": "thread-123"}),
        *parser.feed_json({"type": "turn.started"}),
        *parser.feed_json(
            {
                "type": "item.completed",
                "item": {
                    "id": "id-0003",
                    "type": "agent_message",
                    "text": "session id: 11111111-1111-4111-8111-111111111111\nPONG",
                },
            }
        ),
        *parser.feed_json(
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 15374,
                    "cached_input_tokens": 7808,
                    "cache_write_input_tokens": 0,
                    "output_tokens": 6,
                    "reasoning_output_tokens": 0,
                },
            }
        ),
    ]
    from coding_agent_cli.events import MessageCompleted, MessageStarted, SessionIdentified, TextDelta, UsageUpdated
    from coding_agent_cli.types import Usage

    assert events == [
        SessionIdentified(session_id="thread-123", entity_id=None),
        MessageStarted(entity_id="id-0003"),
        TextDelta(text="session id: 11111111-1111-4111-8111-111111111111\nPONG", entity_id="id-0003"),
        MessageCompleted(entity_id="id-0003"),
        UsageUpdated(usage=Usage(input=15374, output=6, cache_read=7808, cache_write=0)),
    ]
    facts = parser.finish({})
    assert facts.session_id == "thread-123"
    assert facts.model is None
    assert facts.num_turns is None


def test_parser_no_session_id_regex_over_model_text(tmp_path: Path) -> None:
    parser = CodexDriver().parser(_req(tmp_path))
    list(
        parser.feed_json(
            {
                "type": "item.completed",
                "item": {
                    "id": "id-0001",
                    "type": "agent_message",
                    "text": "session id: 11111111-1111-4111-8111-111111111111",
                },
            }
        )
    )
    facts = parser.finish({})
    assert facts.session_id is None


def test_command_execution_produces_tool_started_with_activity_command(tmp_path: Path) -> None:
    from coding_agent_cli.events import ToolCompleted, ToolStarted

    parser = CodexDriver().parser(_req(tmp_path))
    started = list(
        parser.feed_json(
            {
                "type": "item.started",
                "item": {
                    "id": "id-0004",
                    "type": "command_execution",
                    "command": "/usr/bin/zsh -lc ls",
                    "aggregated_output": "",
                    "exit_code": None,
                    "status": "in_progress",
                },
            }
        )
    )
    completed = list(
        parser.feed_json(
            {
                "type": "item.completed",
                "item": {
                    "id": "id-0004",
                    "type": "command_execution",
                    "command": "/usr/bin/zsh -lc ls",
                    "aggregated_output": "calc.py\nhello.txt\n",
                    "exit_code": 0,
                    "status": "completed",
                },
            }
        )
    )
    failed = list(
        parser.feed_json(
            {
                "type": "item.completed",
                "item": {
                    "id": "id-0005",
                    "type": "command_execution",
                    "command": "/usr/bin/zsh -lc false",
                    "aggregated_output": "boom\n",
                    "exit_code": 1,
                    "status": "failed",
                },
            }
        )
    )
    assert started == [
        ToolStarted(
            tool="command_execution",
            activity="command",
            input={"command": "/usr/bin/zsh -lc ls"},
            entity_id="id-0004",
        )
    ]
    assert completed == [
        ToolCompleted(
            tool="command_execution",
            status="completed",
            output="calc.py\nhello.txt\n",
            entity_id="id-0004",
        )
    ]
    assert failed[-1] == ToolCompleted(
        tool="command_execution",
        status="error",
        output="boom\n",
        entity_id="id-0005",
    )


def test_file_change_produces_file_changed(tmp_path: Path) -> None:
    from coding_agent_cli.events import FileChanged, ToolCompleted, ToolStarted

    parser = CodexDriver().parser(_req(tmp_path))
    started = list(
        parser.feed_json(
            {
                "type": "item.started",
                "item": {
                    "id": "id-0005",
                    "type": "file_change",
                    "changes": [{"path": "/work/repo/hello.txt", "kind": "update"}],
                    "status": "in_progress",
                },
            }
        )
    )
    completed = list(
        parser.feed_json(
            {
                "type": "item.completed",
                "item": {
                    "id": "id-0005",
                    "type": "file_change",
                    "changes": [
                        {"path": "/work/repo/hello.txt", "kind": "update"},
                        {"path": "/work/repo/new.txt", "kind": "add"},
                        {"path": "/work/repo/old.txt", "kind": "delete"},
                    ],
                    "status": "completed",
                },
            }
        )
    )
    assert started == [
        ToolStarted(
            tool="file_change",
            activity="tool_call",
            input={"changes": [{"path": "/work/repo/hello.txt", "kind": "update"}]},
            entity_id="id-0005",
        )
    ]
    assert completed == [
        ToolCompleted(tool="file_change", status="completed", output=None, entity_id="id-0005"),
        FileChanged(path="/work/repo/hello.txt", change="modified", evidence="reported", entity_id="id-0005"),
        FileChanged(path="/work/repo/new.txt", change="added", evidence="reported", entity_id="id-0005"),
        FileChanged(path="/work/repo/old.txt", change="deleted", evidence="reported", entity_id="id-0005"),
    ]


@pytest.mark.parametrize("kind", ["create", "modify", "remove"])
def test_file_change_uses_only_codex_patch_kinds(tmp_path: Path, kind: str) -> None:
    from coding_agent_cli.events import FileChanged

    parser = CodexDriver().parser(_req(tmp_path))
    events = list(
        parser.feed_json(
            {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "a", "kind": kind}]}}
        )
    )
    assert isinstance(events[-1], FileChanged)
    assert events[-1].change == "unknown"


def test_mcp_tool_name_uses_schema_field_consistently(tmp_path: Path) -> None:
    parser = CodexDriver().parser(_req(tmp_path))
    started = list(
        parser.feed_json({"type": "item.started", "item": {"type": "mcp_tool_call", "name": "unsupported-alias"}})
    )
    completed = list(
        parser.feed_json(
            {
                "type": "item.completed",
                "item": {"type": "mcp_tool_call", "name": "unsupported-alias", "status": "completed"},
            }
        )
    )
    assert started == []
    assert completed == []


def test_parser_mcp_web_search_reasoning_error_item_and_todo_list(tmp_path: Path) -> None:
    from coding_agent_cli.events import Notice, ReasoningDelta, ToolCompleted, ToolStarted

    parser = CodexDriver().parser(_req(tmp_path))
    events = [
        *parser.feed_json({"type": "item.started", "item": {"id": "id-1", "type": "mcp_tool_call", "tool": "fetch"}}),
        *parser.feed_json(
            {
                "type": "item.completed",
                "item": {"id": "id-1", "type": "mcp_tool_call", "tool": "fetch", "status": "completed", "result": "ok"},
            }
        ),
        *parser.feed_json({"type": "item.started", "item": {"id": "id-2", "type": "web_search", "query": "python"}}),
        *parser.feed_json(
            {"type": "item.completed", "item": {"id": "id-2", "type": "web_search", "status": "completed"}}
        ),
        *parser.feed_json({"type": "item.completed", "item": {"id": "id-3", "type": "reasoning", "text": "thinking"}}),
        *parser.feed_json({"type": "item.completed", "item": {"id": "id-4", "type": "error", "message": "warn"}}),
        *parser.feed_json({"type": "item.completed", "item": {"id": "id-5", "type": "todo_list", "items": []}}),
    ]
    assert events == [
        ToolStarted(tool="fetch", activity="tool_call", input=None, entity_id="id-1"),
        ToolCompleted(tool="fetch", status="completed", output="ok", entity_id="id-1"),
        ToolStarted(tool="web_search", activity="tool_call", input=None, entity_id="id-2"),
        ToolCompleted(tool="web_search", status="completed", output=None, entity_id="id-2"),
        ReasoningDelta(text="thinking", entity_id="id-3"),
        Notice(code="error", message="warn", entity_id="id-4"),
    ]


@pytest.mark.parametrize("with_id", [False, True])
@pytest.mark.parametrize("with_start", [False, True])
def test_tool_completion_is_always_paired(with_id: bool, with_start: bool, tmp_path: Path) -> None:
    from coding_agent_cli.events import ToolCompleted, ToolStarted

    parser = CodexDriver().parser(_req(tmp_path))
    item = {"type": "web_search", "query": "python"}
    if with_id:
        item["id"] = "search-1"
    events = []
    if with_start:
        events.extend(parser.feed_json({"type": "item.started", "item": item}))
    events.extend(parser.feed_json({"type": "item.completed", "item": item}))
    assert isinstance(events[0], ToolStarted)
    assert isinstance(events[-1], ToolCompleted)
    assert [type(event) for event in events] == [ToolStarted, ToolCompleted]
    assert events[0].entity_id == ("search-1" if with_id else None)
    assert events[-1].entity_id == ("search-1" if with_id else None)


@pytest.mark.parametrize("with_id", [False, True])
def test_consecutive_completed_only_tools_are_each_paired(with_id: bool, tmp_path: Path) -> None:
    from coding_agent_cli.events import ToolCompleted, ToolStarted

    parser = CodexDriver().parser(_req(tmp_path))
    events = []
    for index in range(2):
        item = {"type": "file_change", "status": "completed", "changes": []}
        if with_id:
            item["id"] = f"change-{index}"
        events.extend(parser.feed_json({"type": "item.completed", "item": item}))
    assert [type(event) for event in events] == [ToolStarted, ToolCompleted, ToolStarted, ToolCompleted]


def test_tool_status_error_alias_is_not_a_failure(tmp_path: Path) -> None:
    from coding_agent_cli.events import ToolCompleted

    parser = CodexDriver().parser(_req(tmp_path))
    item = {"id": "call-1", "type": "mcp_tool_call", "tool": "fetch", "status": "error"}
    events = list(parser.feed_json({"type": "item.completed", "item": item}))
    assert isinstance(events[-1], ToolCompleted)
    assert events[-1].status == "unknown"


def test_empty_agent_message_emits_empty_delta(tmp_path: Path) -> None:
    from coding_agent_cli.events import MessageCompleted, MessageStarted, TextDelta

    parser = CodexDriver().parser(_req(tmp_path))
    assert list(parser.feed_json({"type": "item.completed", "item": {"type": "agent_message", "text": ""}})) == [
        MessageStarted(entity_id=None),
        TextDelta(text="", entity_id=None),
        MessageCompleted(entity_id=None),
    ]


def test_specific_codex_error_survives_later_generic_and_success_clears(tmp_path: Path) -> None:
    parser = CodexDriver().parser(_req(tmp_path))
    list(parser.feed_json({"type": "error", "message": "401 Unauthorized: missing authentication"}))
    list(parser.feed_json({"type": "turn.failed", "error": {"message": "stream closed"}}))
    facts = parser.finish({})
    assert facts.error is not None
    assert facts.error.code == ErrorCode.AUTH
    list(parser.feed_json({"type": "turn.completed"}))
    assert parser.finish({}).error is None


def test_command_execution_without_integer_exit_code_is_unknown(tmp_path: Path) -> None:
    from coding_agent_cli.events import ToolCompleted

    parser = CodexDriver().parser(_req(tmp_path))
    events = list(
        parser.feed_json({"type": "item.completed", "item": {"type": "command_execution", "status": "completed"}})
    )
    assert events[-1] == ToolCompleted(tool="command_execution", status="unknown", output=None, entity_id=None)


def test_turn_failed_auth_produces_agent_fatal(tmp_path: Path) -> None:
    from coding_agent_cli._classify import RunFacts, classify
    from coding_agent_cli.types import Outcome

    parser = CodexDriver().parser(_req(tmp_path))
    list(parser.feed_json({"type": "error", "message": "Reconnecting... 1/5"}))
    list(
        parser.feed_json(
            {
                "type": "turn.failed",
                "error": {"message": "unexpected status 401 Unauthorized: Missing bearer or basic authentication"},
            }
        )
    )
    facts = parser.finish({})
    assert facts.error is not None
    assert facts.error.code == ErrorCode.AUTH
    result = classify(RunFacts(returncode=1), facts, text="")
    assert result.outcome == Outcome.AGENT_FATAL
    assert result.error is not None
    assert result.error.code == ErrorCode.AUTH
    assert result.model is None


def test_parser_unstructured_stdout_goes_to_error_text(tmp_path: Path) -> None:
    parser = CodexDriver().parser(_req(tmp_path))
    assert list(parser.feed_text("fatal panic on stdout", stream="stdout")) == []
    facts = parser.finish({})
    assert facts.error_text == "fatal panic on stdout"


_CODEX_VERSIONS = ("0.169.0", "0.173.0")


def _codex_scenarios(version: str) -> list[str]:
    directory = Path(__file__).parent / "fixtures" / "recorded" / "codex" / version
    return sorted(p.name.removesuffix(".meta.json") for p in directory.glob("*.meta.json"))


@pytest.mark.parametrize(
    ("version", "scenario"),
    [(version, scenario) for version in _CODEX_VERSIONS for scenario in _codex_scenarios(version)],
)
def test_recorded_codex_replay_and_truncation(tmp_path: Path, version: str, scenario: str) -> None:
    import json

    from coding_agent_cli.events import RunCompleted, TextDelta
    from coding_agent_cli.types import Outcome
    from tests.replay import FIXTURES, replay, replay_truncated

    meta = json.loads((FIXTURES / "codex" / version / f"{scenario}.meta.json").read_text(encoding="utf-8"))
    events, result = replay(CodexDriver().parser(_req(tmp_path)), "codex", version, scenario)

    assert result.outcome == Outcome(meta["outcome"])
    actual_code = result.error.code.value if result.error is not None else None
    assert actual_code == meta["code"]
    assert result.model is None
    assert isinstance(events[-1], RunCompleted)
    assert [e.sequence for e in events] == list(range(1, len(events) + 1))

    text_deltas = [e for e in events if isinstance(e, TextDelta)]
    for index, delta in enumerate(text_deltas, 1):
        _, truncated = replay_truncated(
            CodexDriver().parser(_req(tmp_path)),
            "codex",
            version,
            scenario,
            after_text_deltas=index,
        )
        assert truncated.text == delta.text
        assert truncated.model is None


_ROLLOUT_DIR = Path(__file__).parent / "fixtures" / "recorded" / "codex" / "0.173.0"


def _completed_turn_scenarios(directory: Path = _ROLLOUT_DIR) -> list[str]:
    """Scenarios whose recorded stdout has a ``turn.completed`` line. Each needs a rollout fixture."""
    found = []
    for path in sorted(directory.glob("*.stdout.jsonl")):
        lines = path.read_text(encoding="utf-8").splitlines()
        if any(json.loads(line).get("type") == "turn.completed" for line in lines if line.strip().startswith("{")):
            found.append(path.name.removesuffix(".stdout.jsonl"))
    return found


def _rollout_replay_scenarios(directory: Path = _ROLLOUT_DIR) -> list[str]:
    """Completed-turn scenarios plus every scenario that has a rollout fixture."""
    with_rollout = {p.name.removesuffix(".rollout.jsonl") for p in directory.glob("*.rollout.jsonl")}
    return sorted(set(_completed_turn_scenarios(directory)) | with_rollout)


_ROLLOUT_SCENARIOS = _rollout_replay_scenarios()


def test_rollout_replay_scenarios_are_the_union_of_completed_turns_and_rollout_files(tmp_path: Path) -> None:
    completed = json.dumps({"type": "turn.completed", "usage": {}}) + "\n"
    failed = json.dumps({"type": "turn.failed", "error": {"message": "x"}}) + "\n"
    (tmp_path / "a.stdout.jsonl").write_text(completed, encoding="utf-8")
    (tmp_path / "b.stdout.jsonl").write_text(completed, encoding="utf-8")
    (tmp_path / "b.rollout.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "c.stdout.jsonl").write_text(failed, encoding="utf-8")
    (tmp_path / "c.rollout.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "d.stdout.jsonl").write_text(failed, encoding="utf-8")

    assert _rollout_replay_scenarios(tmp_path) == ["a", "b", "c"]


def test_recorded_rollout_scenarios_include_plain() -> None:
    assert "plain" in _ROLLOUT_SCENARIOS


@pytest.mark.parametrize("scenario", _ROLLOUT_SCENARIOS)
def test_recorded_codex_rollout_gives_context_used(tmp_path: Path, scenario: str) -> None:
    from tests.replay import FIXTURES, replay

    directory = FIXTURES / "codex" / "0.173.0"
    rollout = directory / f"{scenario}.rollout.jsonl"
    assert rollout.is_file(), f"{scenario} completed a turn but has no rollout fixture"
    data = rollout.read_bytes()
    lines = [json.loads(line) for line in data.decode("utf-8").splitlines()]
    mapped_id = lines[0]["payload"]["id"]
    last = [line["payload"]["info"] for line in lines[1:] if line["payload"]["type"] == "token_count"][-1]
    usage = last["last_token_usage"]
    expected = usage["input_tokens"] + usage["output_tokens"] - usage["reasoning_output_tokens"]
    path = Path(f"/codex/sessions/2026/12/11/rollout-2026-12-11T00-00-00-{mapped_id}.jsonl")

    _, without = replay(CodexDriver().parser(_req(tmp_path)), "codex", "0.173.0", scenario)
    _, result = replay(CodexDriver().parser(_req(tmp_path)), "codex", "0.173.0", scenario, read_back={path: data})

    assert without.usage.context_used is None
    assert result.usage.context_used == expected
    assert result.usage.context_window == last["model_context_window"]


async def test_codex_driver_run_end_to_end(tmp_path: Path) -> None:
    import asyncio

    from coding_agent_cli.events import Event, RunCompleted, TextDelta
    from coding_agent_cli.types import Outcome

    script = tmp_path / "fake_codex.py"
    script.write_text(
        "\n".join(
            [
                "import sys",
                "sys.stdin.read()",
                'print(\'{"type": "thread.started", "thread_id": "sess-e2e"}\', flush=True)',
                'print(\'{"type": "item.completed", "item": '
                '{"id": "m1", "type": "agent_message", "text": "ok"}}\', flush=True)',
                'print(\'{"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}}\', flush=True)',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    launcher = install_launcher(tmp_path, "codex", script)

    seen: list[Event] = []
    async with asyncio.timeout(10):
        result = await CodexDriver().run(
            _req(tmp_path, executable=str(launcher)),
            on_event=seen.append,
        )

    assert result.outcome == Outcome.SUCCESS
    assert result.text == "ok"
    assert result.session_id == "sess-e2e"
    assert result.model is None
    assert any(isinstance(e, TextDelta) and e.text == "ok" for e in seen)
    assert isinstance(seen[-1], RunCompleted)


_SID = "0199a213-81c0-7800-8aa1-bbab2a035a02"
_OTHER_SID = "0199a213-81c0-7800-8aa1-bbab2a035a03"
_TURN_USAGE = Usage(input=10, output=2, cache_read=3, cache_write=0)


def _meta_line(sid: str = _SID) -> str:
    return json.dumps({"type": "session_meta", "payload": {"id": sid, "cwd": "/work"}})


def _token_line(
    *,
    input_tokens: int | None = 19288,
    output_tokens: int | None = 80,
    reasoning: int | None = 0,
    window: object = 258400,
    total_input: int = 999999,
) -> str:
    last: dict[str, object] = {"cached_input_tokens": 7040, "cache_write_input_tokens": 0}
    if input_tokens is not None:
        last["input_tokens"] = input_tokens
    if output_tokens is not None:
        last["output_tokens"] = output_tokens
    if reasoning is not None:
        last["reasoning_output_tokens"] = reasoning
    info: dict[str, object] = {
        "last_token_usage": last,
        "total_token_usage": {"input_tokens": total_input, "output_tokens": 5, "reasoning_output_tokens": 0},
    }
    if window is not None:
        info["model_context_window"] = window
    return json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": info}})


def _null_info_line() -> str:
    return json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": None}})


def _rollout(*lines: str, sid: str = _SID, terminate: bool = True) -> Mapping[Path, bytes]:
    data = "\n".join(lines) + ("\n" if terminate else "")
    return {Path(f"/codex/sessions/2026/12/11/rollout-2026-12-11T00-00-00-{sid}.jsonl"): data.encode("utf-8")}


def _finish(read_back: Mapping[Path, bytes], *, thread_id: str | None = _SID, requested: str | None = None) -> Usage:
    parser = _CodexParser(requested_session=requested)
    if thread_id is not None:
        parser.feed_json({"type": "thread.started", "thread_id": thread_id})
    parser.feed_json(
        {
            "type": "turn.completed",
            "usage": {"input_tokens": 10, "output_tokens": 2, "cached_input_tokens": 3, "cache_write_input_tokens": 0},
        }
    )
    return parser.finish(read_back).usage


def test_finish_reads_context_from_last_token_count() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line()))
    assert usage.context_used == 19368
    assert usage.context_window == 258400
    assert (usage.input, usage.output, usage.cache_read, usage.cache_write) == (10, 2, 3, 0)


def test_finish_last_token_count_wins_over_larger_earlier_one() -> None:
    usage = _finish(
        _rollout(
            _meta_line(),
            _token_line(input_tokens=90000, output_tokens=500, window=1000000),
            _token_line(input_tokens=100, output_tokens=20, window=2000),
        )
    )
    assert usage.context_used == 120
    assert usage.context_window == 2000


def test_finish_subtracts_reasoning_tokens() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line(input_tokens=1000, output_tokens=300, reasoning=120)))
    assert usage.context_used == 1180


def test_finish_ignores_total_token_usage() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line(input_tokens=50, output_tokens=5, total_input=777777)))
    assert usage.context_used == 55


def test_finish_skips_trailing_null_info_and_unrelated_lines() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line(), _null_info_line(), "not json", "[1, 2]", '{"type": "other"}'))
    assert usage.context_used == 19368


@pytest.mark.parametrize("window", [None, 0, -5, "abc", True])
def test_finish_without_valid_window_keeps_context_used(window: object) -> None:
    usage = _finish(_rollout(_meta_line(), _token_line(window=window)))
    assert usage.context_used == 19368
    assert usage.context_window is None


def test_finish_window_missing_key() -> None:
    line = json.loads(_token_line())
    del line["payload"]["info"]["model_context_window"]
    usage = _finish(_rollout(_meta_line(), json.dumps(line)))
    assert usage.context_used == 19368
    assert usage.context_window is None


def test_finish_window_comes_from_same_line_as_used() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line(window=5000), _token_line(window=None)))
    assert usage.context_used == 19368
    assert usage.context_window is None


def _assert_no_context(usage: Usage) -> None:
    assert usage.context_used is None
    assert usage.context_window is None
    assert (usage.input, usage.output, usage.cache_read, usage.cache_write) == (10, 2, 3, 0)


def test_finish_wrong_session_meta_id_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(_OTHER_SID), _token_line())))


def test_finish_first_line_not_session_meta_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_token_line(), _meta_line(), _token_line())))


def test_finish_malformed_first_line_is_ignored() -> None:
    _assert_no_context(_finish(_rollout("not json", _token_line())))


def test_finish_file_name_for_other_session_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(), _token_line(), sid=_OTHER_SID)))


def test_finish_without_token_count_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line())))


def test_finish_info_null_only_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(), _null_info_line())))


def test_finish_missing_reasoning_tokens_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(), _token_line(reasoning=None))))


@pytest.mark.parametrize("missing", ["input_tokens", "output_tokens"])
def test_finish_missing_input_or_output_is_ignored(missing: str) -> None:
    kwargs: dict[str, object] = {missing: None}
    _assert_no_context(_finish(_rollout(_meta_line(), _token_line(**kwargs))))  # type: ignore[arg-type]


def test_finish_negative_used_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(), _token_line(input_tokens=10, output_tokens=5, reasoning=50))))


def test_finish_last_line_without_newline_is_ignored() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(), _token_line(), terminate=False)))


def test_finish_unterminated_last_line_does_not_hide_earlier_valid_line() -> None:
    usage = _finish(
        _rollout(_meta_line(), _token_line(), _token_line(input_tokens=1, output_tokens=1), terminate=False)
    )
    assert usage.context_used == 19368


def test_finish_resume_uses_requested_session_without_thread_started() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line()), thread_id=None, requested=_SID)
    assert usage.context_used == 19368
    assert usage.context_window == 258400


def test_finish_thread_started_overrides_requested_session() -> None:
    read_back = {
        **_rollout(_meta_line(_SID), _token_line()),
        **_rollout(_meta_line(_OTHER_SID), _token_line(input_tokens=1, output_tokens=1), sid=_OTHER_SID),
    }
    usage = _finish(read_back, thread_id=_OTHER_SID, requested=_SID)
    assert usage.context_used == 2


def test_finish_without_any_session_ignores_rollout() -> None:
    _assert_no_context(_finish(_rollout(_meta_line(), _token_line()), thread_id=None))


def test_finish_empty_read_back_keeps_turn_usage() -> None:
    usage = _finish({})
    assert usage == _TURN_USAGE


def _rollout_path(home: Path, *, day: str = "2026/12/11", sid: str = _SID) -> Path:
    folder = home / "sessions" / day
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"rollout-2026-12-11T00-00-00-{sid}.jsonl"


def _write_rollout(home: Path, *, day: str = "2026/12/11", sid: str = _SID, marker: int = 1) -> Path:
    path = _rollout_path(home, day=day, sid=sid)
    path.write_text(
        "\n".join([_meta_line(sid), _token_line(input_tokens=marker, output_tokens=0)]) + "\n", encoding="utf-8"
    )
    return path


def _isolate_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the default Codex home at an empty temp folder and clear ``CODEX_HOME``."""
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return fake_home


def _hook(tmp_path: Path, session_id: str | None = _SID, **env: str) -> Mapping[Path, bytes]:
    return CodexDriver()._post_exit_read_back(_req(tmp_path, env=env), session_id)


def test_hook_returns_path_and_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _write_rollout(home)
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {path: path.read_bytes()}


def test_hook_prefers_request_env_over_process_env_and_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = _isolate_home(monkeypatch, tmp_path)
    req_home, env_home = tmp_path / "req_home", tmp_path / "env_home"
    req_path = _write_rollout(req_home, marker=1)
    _write_rollout(env_home, marker=2)
    _write_rollout(fake_home / ".codex", marker=3)
    monkeypatch.setenv("CODEX_HOME", str(env_home))
    assert list(_hook(tmp_path, CODEX_HOME=str(req_home))) == [req_path]


def test_hook_uses_process_env_when_request_env_is_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = _isolate_home(monkeypatch, tmp_path)
    env_home = tmp_path / "env_home"
    env_path = _write_rollout(env_home, marker=2)
    _write_rollout(fake_home / ".codex", marker=3)
    monkeypatch.setenv("CODEX_HOME", str(env_home))
    assert list(_hook(tmp_path, CODEX_HOME="")) == [env_path]
    assert list(_hook(tmp_path)) == [env_path]


def test_hook_uses_default_home_when_nothing_is_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = _isolate_home(monkeypatch, tmp_path)
    default_path = _write_rollout(fake_home / ".codex", marker=3)
    assert list(_hook(tmp_path)) == [default_path]
    monkeypatch.setenv("CODEX_HOME", "")
    assert list(_hook(tmp_path, CODEX_HOME="")) == [default_path]


def test_hook_searches_newest_day_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    _write_rollout(home, day="2025/12/31", marker=1)
    _write_rollout(home, day="2026/01/05", marker=2)
    newest = _write_rollout(home, day="2026/01/20", marker=3)
    (home / "sessions" / "2026" / "02").mkdir()
    (home / "sessions" / "2027").mkdir()
    (home / "sessions" / "latest" / "01").mkdir(parents=True)
    _write_rollout(home / "sessions" / "latest", day="01/01", marker=4)
    assert list(_hook(tmp_path, CODEX_HOME=str(home))) == [newest]


def test_hook_skips_newer_days_without_matching_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    older = _write_rollout(home, day="2026/01/05", marker=1)
    _write_rollout(home, day="2026/01/20", sid=_OTHER_SID, marker=2)
    assert list(_hook(tmp_path, CODEX_HOME=str(home))) == [older]


def test_hook_missing_sessions_folder_gives_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    assert _hook(tmp_path, CODEX_HOME=str(tmp_path / "absent")) == {}


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_hook_symlinked_sessions_folder_gives_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    real = tmp_path / "real_home"
    _write_rollout(real)
    home = tmp_path / "codex_home"
    home.mkdir()
    (home / "sessions").symlink_to(real / "sessions", target_is_directory=True)
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_hook_symlinked_day_folder_gives_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    real = tmp_path / "real_home"
    _write_rollout(real, day="2026/12/11")
    home = tmp_path / "codex_home"
    (home / "sessions" / "2026" / "12").mkdir(parents=True)
    (home / "sessions" / "2026" / "12" / "11").symlink_to(
        real / "sessions" / "2026" / "12" / "11", target_is_directory=True
    )
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_hook_symlinked_rollout_file_gives_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    target = _write_rollout(tmp_path / "real_home")
    home = tmp_path / "codex_home"
    _rollout_path(home).symlink_to(target)
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}


def test_hook_ignores_directory_with_rollout_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    _rollout_path(home).mkdir(parents=True)
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}


@pytest.mark.parametrize("session_id", [None, "", "sess-e2e", f"{_SID}x", f"../{_SID}"])
def test_hook_non_uuid_session_id_skips_file_system(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_id: str | None
) -> None:
    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("file system access")

    with monkeypatch.context() as patch:
        for name in ("scandir", "listdir", "open", "stat", "lstat", "fstat"):
            patch.setattr(os, name, forbidden)
        patch.setattr(Path, "home", classmethod(lambda cls: forbidden()))
        assert CodexDriver()._post_exit_read_back(_req(tmp_path, env={"CODEX_HOME": str(tmp_path)}), session_id) == {}


def test_hook_reads_small_file_in_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _rollout_path(home)
    body = "\n".join([_meta_line(), *(json.dumps({"n": n}) for n in range(50)), _token_line()]) + "\n"
    path.write_text(body, encoding="utf-8", newline="\n")
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {path: body.encode("utf-8")}


def test_hook_large_file_returns_first_line_and_line_aligned_tail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _rollout_path(home)
    filler = [json.dumps({"n": n, "pad": "x" * 990}) for n in range(2300)]
    last = _token_line(input_tokens=7, output_tokens=3)
    path.write_text("\n".join([_meta_line(), *filler, last]) + "\n", encoding="utf-8", newline="\n")
    size = path.stat().st_size
    assert size > 2 * 1024 * 1024

    result = _hook(tmp_path, CODEX_HOME=str(home))

    data = result[path]
    assert len(data) <= 2 * 1024 * 1024 + 64 * 1024 + 1
    lines = data.decode("utf-8").split("\n")
    assert lines[-1] == ""
    assert lines[0] == _meta_line()
    assert lines[-2] == last
    parsed = [json.loads(line) for line in lines[:-1]]
    numbers = [entry["n"] for entry in parsed if "n" in entry]
    assert numbers == list(range(numbers[0], 2300))
    assert numbers[0] > 0
    assert _finish(result).context_used == 10


def test_hook_unreadable_file_gives_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _write_rollout(home)
    path.chmod(0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("process can read files without permission")
        assert _hook(tmp_path, CODEX_HOME=str(home)) == {}
    finally:
        path.chmod(0o600)


async def test_codex_driver_run_reads_context_from_rollout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from coding_agent_cli.events import Event, RunCompleted, UsageUpdated
    from coding_agent_cli.types import Outcome

    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    _rollout_path(home).write_text("\n".join([_meta_line(), _token_line()]) + "\n", encoding="utf-8")
    script = tmp_path / "fake_codex.py"
    script.write_text(
        "\n".join(
            [
                "import sys",
                "sys.stdin.read()",
                f'print(\'{{"type": "thread.started", "thread_id": "{_SID}"}}\', flush=True)',
                'print(\'{"type": "item.completed", "item": '
                '{"id": "m1", "type": "agent_message", "text": "ok"}}\', flush=True)',
                'print(\'{"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}}\', flush=True)',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    launcher = install_launcher(tmp_path, "codex", script)

    seen: list[Event] = []
    async with asyncio.timeout(10):
        result = await CodexDriver().run(
            _req(tmp_path, executable=str(launcher), env={"CODEX_HOME": str(home)}),
            on_event=seen.append,
        )

    assert result.outcome == Outcome.SUCCESS
    assert result.usage == Usage(input=10, output=2, context_used=19368, context_window=258400)
    assert isinstance(seen[-1], RunCompleted)
    updates = [event for event in seen if isinstance(event, UsageUpdated)]
    assert updates[-1].usage == result.usage
    assert seen.index(updates[-1]) == len(seen) - 2


_TAIL_BYTES = 2 * 1024 * 1024


def test_read_rollout_opens_without_blocking_on_fifo_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    nonblock = getattr(os, "O_NONBLOCK", 0)
    if not nonblock:
        pytest.skip("platform has no O_NONBLOCK")
    path = _write_rollout(tmp_path / "codex_home")
    flags_seen: list[int] = []
    real_open = os.open

    def recording_open(target: str, flags: int, *args: int, **kwargs: object) -> int:
        flags_seen.append(flags)
        return real_open(target, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", recording_open)
    assert _read_rollout(str(path)) is not None
    assert flags_seen
    assert all(flags & nonblock for flags in flags_seen)


def test_read_rollout_large_file_without_newline_in_header_gives_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _rollout_path(home)
    header = json.dumps({"type": "session_meta", "payload": {"id": _SID, "pad": "x" * 70000}})
    filler = [json.dumps({"n": n, "pad": "x" * 990}) for n in range(2300)]
    path.write_text("\n".join([header, *filler, _token_line()]) + "\n", encoding="utf-8")
    assert path.stat().st_size > _TAIL_BYTES
    assert _read_rollout(str(path)) is None
    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}


def test_hook_large_file_keeps_first_tail_line_at_exact_offset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _rollout_path(home)
    extras = b'{"type": "other"}\n'
    token = json.loads(_token_line(input_tokens=7, output_tokens=3))
    token["pad"] = ""
    base = len(json.dumps(token).encode("utf-8")) + 1
    token["pad"] = "x" * (_TAIL_BYTES - len(extras) - base)
    token_bytes = json.dumps(token).encode("utf-8") + b"\n"
    assert len(token_bytes) + len(extras) == _TAIL_BYTES
    path.write_bytes(_meta_line().encode("utf-8") + b"\n" + token_bytes + extras)
    assert path.stat().st_size > _TAIL_BYTES

    result = _hook(tmp_path, CODEX_HOME=str(home))

    assert _finish(result).context_used == 10


def test_finish_deeply_nested_line_does_not_hide_earlier_valid_line() -> None:
    nested = "[" * 200000 + "]" * 200000
    usage = _finish(_rollout(_meta_line(), _token_line(), nested))
    assert usage.context_used == 19368


@pytest.mark.parametrize("source", ["request", "process"])
def test_hook_resolves_relative_codex_home_from_request_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    _isolate_home(monkeypatch, tmp_path)
    work = tmp_path / "work"
    path = _write_rollout(work / "rel_home")
    env: dict[str, str] = {}
    if source == "request":
        env["CODEX_HOME"] = "rel_home"
    else:
        monkeypatch.setenv("CODEX_HOME", "rel_home")
    result = CodexDriver()._post_exit_read_back(_req(work, env=env), _SID)
    assert result == {path: path.read_bytes()}


class _ListedEntries:
    """Context manager and iterator over fixed names. Counts each entry it gives in ``given[index]``."""

    def __init__(self, folder: str, names: list[str], given: list[int], index: int) -> None:
        self._folder = folder
        self._names = iter(names)
        self._given = given
        self._index = index

    def __enter__(self) -> _ListedEntries:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def __iter__(self) -> _ListedEntries:
        return self

    def __next__(self) -> SimpleNamespace:
        name = next(self._names)
        self._given[self._index] += 1
        return SimpleNamespace(
            name=name,
            path=os.path.join(self._folder, name),
            is_dir=lambda follow_symlinks=True: name.isdigit(),
            is_file=lambda follow_symlinks=True: not name.isdigit(),
        )


def _patch_scandir(monkeypatch: pytest.MonkeyPatch, listings: dict[Path, list[str]]) -> list[int]:
    """Replace ``os.scandir`` with fixed listings. Return the entry count given by each scan, in scan order."""
    given: list[int] = []

    def fake_scandir(path: str) -> _ListedEntries:
        given.append(0)
        return _ListedEntries(path, listings[Path(path)], given, len(given) - 1)

    monkeypatch.setattr(os, "scandir", fake_scandir)
    return given


def test_hook_rollout_search_never_takes_more_entries_than_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    sessions = home / "sessions"
    sessions.mkdir(parents=True)
    budget = 10
    monkeypatch.setattr("coding_agent_cli._drivers.codex._ROLLOUT_MAX_ENTRIES", budget)
    day = sessions / "2026" / "12" / "11"
    given = _patch_scandir(
        monkeypatch,
        {
            sessions: ["2026"],
            sessions / "2026": ["12"],
            sessions / "2026" / "12": ["11"],
            day: [f"rollout-2026-12-11T00-00-00-{i}.jsonl" for i in range(50)],
        },
    )

    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}
    assert len(given) == 4
    assert sum(given) <= budget


def test_hook_rollout_match_on_last_allowed_entry_is_returned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    match = _write_rollout(home)
    sessions = home / "sessions"
    day_names = [f"rollout-2026-12-11T00-00-00-{i}.jsonl" for i in range(4)] + [match.name]
    monkeypatch.setattr("coding_agent_cli._drivers.codex._ROLLOUT_MAX_ENTRIES", 3 + len(day_names))
    given = _patch_scandir(
        monkeypatch,
        {
            sessions: ["2026"],
            sessions / "2026": ["12"],
            sessions / "2026" / "12": ["11"],
            match.parent: day_names,
        },
    )

    assert _hook(tmp_path, CODEX_HOME=str(home)) == {match: match.read_bytes()}
    assert sum(given) == 3 + len(day_names)


def test_hook_rollout_no_match_at_limit_gives_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    match = _write_rollout(home)
    sessions = home / "sessions"
    day_names = [f"rollout-2026-12-11T00-00-00-{i}.jsonl" for i in range(5)]
    monkeypatch.setattr("coding_agent_cli._drivers.codex._ROLLOUT_MAX_ENTRIES", 3 + len(day_names))
    given = _patch_scandir(
        monkeypatch,
        {
            sessions: ["2026"],
            sessions / "2026": ["12"],
            sessions / "2026" / "12": ["11"],
            match.parent: day_names,
        },
    )

    assert _hook(tmp_path, CODEX_HOME=str(home)) == {}
    assert sum(given) == 3 + len(day_names)


@pytest.mark.parametrize("error", [RuntimeError("no home"), KeyError("HOME")])
def test_hook_home_lookup_failure_gives_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.delenv("CODEX_HOME", raising=False)

    def failing_home(cls: type[Path]) -> Path:
        raise error

    monkeypatch.setattr(Path, "home", classmethod(failing_home))
    assert _hook(tmp_path) == {}


def test_hook_uppercase_session_id_finds_lowercase_rollout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate_home(monkeypatch, tmp_path)
    home = tmp_path / "codex_home"
    path = _write_rollout(home)
    assert _hook(tmp_path, _SID.upper(), CODEX_HOME=str(home)) == {path: path.read_bytes()}


def test_finish_uppercase_requested_session_reads_lowercase_rollout() -> None:
    usage = _finish(_rollout(_meta_line(), _token_line()), thread_id=None, requested=_SID.upper())
    assert usage.context_used == 19368
    assert usage.context_window == 258400
