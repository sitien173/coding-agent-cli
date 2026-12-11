"""Unit tests for scripts/record_fixtures.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import scripts.record_fixtures as rf  # noqa: E402
from scripts.scrub_fixtures import Scrubber  # noqa: E402


def test_agy_default_scenarios_exclude_auth_failure() -> None:
    scenarios = rf._scenario_specs("agy")
    assert "auth_failure" not in scenarios
    assert "stdin_stream_json" not in scenarios
    assert "large_prompt" in scenarios
    assert "slash_command" in scenarios


def test_build_agy_call_uses_stdin_stream_json_and_print_eq(tmp_path: Path) -> None:
    log_path = tmp_path / "agy.log"
    for scenario in (
        "plain",
        "shell",
        "edit",
        "reasoning",
        "invalid_model",
        "cancel",
        "resume",
        "large_prompt",
        "slash_command",
    ):
        prompt = rf._prompt_for_scenario(scenario, cli="agy")
        argv, stdin_text, env = rf._build_agy_call(
            scenario,
            prompt,
            log_path,
            "sess-123" if scenario == "resume" else "",
            tmp_path / "empty",
        )
        assert env is None
        assert argv[:5] == ["agy", "--output-format", "stream-json", "--input-format", "stream-json"]
        assert argv[-1] == "--print="
        assert "--print" not in argv
        assert not any(prompt in arg for arg in argv)
        if scenario == "slash_command":
            assert "--disable-slash-commands" not in argv
        else:
            assert "--disable-slash-commands" in argv
        if scenario == "resume":
            assert "--conversation" in argv
            assert argv[argv.index("--conversation") + 1] == "sess-123"
            assert "--new-project" not in argv
        else:
            assert "--new-project" in argv
        if scenario in ("shell", "edit"):
            assert "--dangerously-skip-permissions" in argv
        else:
            assert "--dangerously-skip-permissions" not in argv
        if scenario == "reasoning":
            assert "--effort" in argv
            assert argv[argv.index("--effort") + 1] == "low"
        if scenario == "invalid_model":
            assert argv[argv.index("--model") + 1] == "nonexistent-model-xyz-9999"
        else:
            assert argv[argv.index("--model") + 1] == "gemini-3.8-flash-low"

        assert stdin_text is not None
        assert stdin_text.endswith("\n")
        assert stdin_text.count("\n") == 1
        assert json.loads(stdin_text) == {"event": "user", "message": {"content": [{"type": "text", "text": prompt}]}}


def test_agy_large_prompt_and_slash_command_prompts() -> None:
    large = rf._prompt_for_scenario("large_prompt", cli="agy")
    assert len(large.encode("utf-8")) > 131_072
    marker = "LARGE-PROMPT-MARKER-7F3A"
    assert large.endswith(marker)
    assert large.count(marker) == 1
    assert rf._prompt_for_scenario("slash_command", cli="agy") == "/help"


def test_agy_explicit_auth_failure_rejected_before_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail_launch(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("CLI must not be launched for unsupported agy auth_failure")

    monkeypatch.setattr(subprocess, "run", _fail_launch)
    monkeypatch.setattr(subprocess, "Popen", _fail_launch)
    with pytest.raises(ValueError, match="not supported"):
        rf.record_cli("agy", ["auth_failure"])


def test_record_fixtures_sets_dont_write_bytecode_before_scrubber_import() -> None:
    source = (REPO_ROOT / "scripts" / "record_fixtures.py").read_text(encoding="utf-8")
    idx_flag = source.find("sys.dont_write_bytecode = True")
    idx_import = source.find("from scripts.scrub_fixtures import")
    assert idx_flag != -1
    assert idx_import != -1
    assert idx_flag < idx_import


def test_verified_temp_parent_rejects_path_inside_repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    inside = REPO_ROOT / ".tmp-inside-test"
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(inside))
    with pytest.raises(RuntimeError, match="inside repository root"):
        rf._verified_temp_parent(REPO_ROOT)

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    assert rf._verified_temp_parent(REPO_ROOT) == tmp_path.resolve()


def test_should_cancel_on_line_for_codex_waits_for_agent_message() -> None:
    turn_started = json.dumps({"type": "turn.started"})
    error_item = json.dumps({"type": "item.completed", "item": {"id": "1", "type": "error", "message": "warn"}})
    cmd_item = json.dumps(
        {"type": "item.completed", "item": {"id": "2", "type": "command_execution", "status": "completed"}}
    )
    agent_msg = json.dumps({"type": "item.completed", "item": {"id": "3", "type": "agent_message", "text": "Part 1"}})

    assert not rf._should_cancel_on_line("codex", turn_started)
    assert not rf._should_cancel_on_line("codex", error_item)
    assert not rf._should_cancel_on_line("codex", cmd_item)
    assert rf._should_cancel_on_line("codex", agent_msg)
    assert not rf._should_cancel_on_line(
        "agy", json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": ""}})
    )
    assert not rf._should_cancel_on_line(
        "agy", json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response"}})
    )
    assert rf._should_cancel_on_line(
        "agy", json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "Hi"}})
    )
    assert rf._should_cancel_on_line(
        "claude", json.dumps({"type": "stream_event", "event": {"delta": {"type": "text_delta"}}})
    )


def test_derive_outcome_code_follows_design_precedence() -> None:
    # 1. Cancelled beats everything, including auth and timeout.
    assert rf.derive_outcome_code(
        cancelled=True,
        timed_out=True,
        returncode=-15,
        stdout_text='{"type":"assistant","error":"authentication_failed"}\n',
        stderr_text="",
    ) == ("cancelled", "cancelled")

    # 4. Auth beats timeout (row 4 < row 8).
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=True,
        returncode=1,
        stdout_text='{"type":"assistant","error":"authentication_failed"}\n',
        stderr_text="",
    ) == ("agent_fatal", "auth")

    # 5. Invalid model beats timeout (row 5 < row 8).
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=True,
        returncode=1,
        stdout_text='{"type":"turn.failed","error":{"message":"The model is not supported"}}\n',
        stderr_text="",
    ) == ("request_fatal", "invalid_model")

    # 7. Caller-set limit (max_turns / budget) beats timeout (row 7 < row 8).
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=True,
        returncode=1,
        stdout_text='{"type":"result","is_error":true,"subtype":"error_max_turns"}\n',
        stderr_text="",
    ) == ("limit_reached", "max_turns")

    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text='{"type":"result","is_error":true,"subtype":"error_max_budget_usd"}\n',
        stderr_text="",
    ) == ("limit_reached", "budget")

    # 8. Timeout when no higher-precedence condition matches.
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=True,
        returncode=-9,
        stdout_text="",
        stderr_text="",
    ) == ("retryable", "timeout")

    # 9. Service error (e.g. 503 / 504 / rate limit).
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text="",
        stderr_text="HTTP 503 Service Unavailable",
    ) == ("retryable", "service_error")
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text="",
        stderr_text="HTTP 504 Gateway Timeout",
    ) == ("retryable", "service_error")
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text="",
        stderr_text="unexpected status 504 from upstream",
    ) == ("retryable", "service_error")
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text="",
        stderr_text="HTTP error 504: Gateway Timeout",
    ) == ("retryable", "service_error")
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text='{"type": "error", "error": {"status": 504}}\n',
        stderr_text="",
    ) == ("retryable", "service_error")
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text="",
        stderr_text="unexpected status 401 Unauthorized, see https://example.com:503/x",
    ) != ("retryable", "service_error")

    # 10. Nonzero exit or structured error without more specific code.
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=1,
        stdout_text="",
        stderr_text="Error: When using --print, --output-format=stream-json requires --verbose",
    ) == ("retryable", "execution_error")

    # 11. Zero exit with no text/output.
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=0,
        stdout_text="",
        stderr_text="",
    ) == ("retryable", "no_output")

    # 12. Success with output.
    assert rf.derive_outcome_code(
        cancelled=False,
        timed_out=False,
        returncode=0,
        stdout_text='{"type":"result","subtype":"success","result":"PONG"}\n',
        stderr_text="",
    ) == ("success", None)


@pytest.mark.parametrize(
    ("stdout_text", "expected"),
    [
        # Claude: message_start only or empty result -> no_output
        ('{"type":"stream_event","event":{"type":"message_start"}}\n', ("retryable", "no_output")),
        ('{"type":"result","subtype":"success","result":""}\n', ("retryable", "no_output")),
        # Claude: text_delta, assistant text block, or non-empty result -> success
        (
            '{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"Hi"}}}\n',
            ("success", None),
        ),
        (
            '{"type":"assistant","message":{"content":[{"type":"text","text":"Hi"}]}}\n',
            ("success", None),
        ),
        ('{"type":"result","subtype":"success","result":"PONG"}\n', ("success", None)),
        # Codex: empty agent_message vs non-empty agent_message
        ('{"type":"item.completed","item":{"type":"agent_message","text":""}}\n', ("retryable", "no_output")),
        ('{"type":"item.completed","item":{"type":"agent_message","text":"Part 1"}}\n', ("success", None)),
        # Pi: non-text message_update vs text_delta / assistant text content
        (
            '{"type":"message_update","assistantMessageEvent":{"type":"text_start"}}\n',
            ("retryable", "no_output"),
        ),
        (
            '{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"Hi"}}\n',
            ("success", None),
        ),
        (
            '{"type":"message_end","message":{"role":"assistant","content":[{"type":"text","text":"Hi"}]}}\n',
            ("success", None),
        ),
        # Agy: empty result/step vs text_delta / plain-text fallback
        (
            '{"event":"result","result":{"status":"SUCCESS","response":""}}\n',
            ("retryable", "no_output"),
        ),
        (
            '{"event":"step_update","step_update":{"step_type":"agent_response","text_delta":"Hi"}}\n',
            ("success", None),
        ),
        ("Plain text fallback answer\n", ("success", None)),
    ],
)
def test_derive_outcome_code_checks_non_empty_assistant_text(
    stdout_text: str, expected: tuple[str, str | None]
) -> None:
    assert (
        rf.derive_outcome_code(
            cancelled=False,
            timed_out=False,
            returncode=0,
            stdout_text=stdout_text,
            stderr_text="",
        )
        == expected
    )


def test_record_fixtures_script_does_not_create_pycache(tmp_path: Path) -> None:
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copy2(REPO_ROOT / "scripts" / "record_fixtures.py", scripts_dir / "record_fixtures.py")
    shutil.copy2(REPO_ROOT / "scripts" / "scrub_fixtures.py", scripts_dir / "scrub_fixtures.py")
    proc = subprocess.run(
        [sys.executable, "-I", "scripts/record_fixtures.py", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0
    assert not (scripts_dir / "__pycache__").exists()


def test_committed_meta_json_matches_derived_outcome_code() -> None:
    recorded_dir = REPO_ROOT / "tests" / "fixtures" / "recorded"
    for meta_path in sorted(recorded_dir.rglob("*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        stdout_text = meta_path.with_name(meta_path.name.replace(".meta.json", ".stdout.jsonl")).read_text(
            encoding="utf-8"
        )
        stderr_text = meta_path.with_name(meta_path.name.replace(".meta.json", ".stderr.txt")).read_text(
            encoding="utf-8"
        )
        derived_outcome, derived_code = rf.derive_outcome_code(
            cancelled=bool(meta["cancelled"]),
            timed_out=bool(meta["timed_out"]),
            returncode=meta["returncode"],
            stdout_text=stdout_text,
            stderr_text=stderr_text,
        )
        assert (meta["outcome"], meta["code"]) == (derived_outcome, derived_code), (
            f"{meta_path}: meta has {(meta['outcome'], meta['code'])}, derived {(derived_outcome, derived_code)}"
        )


_RAW_THREAD = "0199a213-81c0-7800-8aa1-bbab2a035a02"


def _rollout_bytes(*objs: object) -> bytes:
    return "".join(json.dumps(obj) + "\n" for obj in objs).encode("utf-8")


def _raw_token_count(*, last: object, total: object, window: object = 258400) -> dict[str, object]:
    info = {"last_token_usage": last, "total_token_usage": total, "model_context_window": window}
    return {"type": "event_msg", "payload": {"type": "token_count", "info": info}}


def _reduced_lines(data: bytes, scrubber: Scrubber) -> list[dict[str, object]]:
    text = rf.reduce_rollout(data, scrubber)
    assert text is not None
    assert text.endswith("\n")
    return [json.loads(line) for line in text.splitlines()]


def test_reduce_rollout_maps_session_id_like_stdout_thread_id() -> None:
    scrubber = Scrubber(home="/h", username="u", hostname="host")
    stdout = scrubber.scrub_jsonl_line(json.dumps({"type": "thread.started", "thread_id": _RAW_THREAD}) + "\n")
    mapped = json.loads(stdout)["thread_id"]
    usage = {"input_tokens": 5, "output_tokens": 2, "reasoning_output_tokens": 0}
    data = _rollout_bytes(
        {"type": "session_meta", "payload": {"id": _RAW_THREAD}},
        _raw_token_count(last=usage, total=usage),
    )
    lines = _reduced_lines(data, scrubber)
    assert mapped != _RAW_THREAD
    assert lines[0] == {"type": "session_meta", "payload": {"id": mapped}}


def test_reduce_rollout_keeps_only_allowed_keys_and_integers() -> None:
    scrubber = Scrubber(home="/h", username="u", hostname="host")
    last = {
        "input_tokens": 19288,
        "cached_input_tokens": 7040,
        "cache_write_input_tokens": 0,
        "output_tokens": 80,
        "reasoning_output_tokens": 12,
        "total_tokens": 19368,
        "prompt": "secret prompt text",
        "ratio": 0.5,
        "flag": True,
    }
    total = {"input_tokens": 40000, "output_tokens": 90, "reasoning_output_tokens": 12, "note": "text"}
    data = _rollout_bytes(
        {"type": "session_meta", "payload": {"id": _RAW_THREAD, "cwd": "/work", "instructions": "do things"}},
        {"type": "turn_context", "payload": {"cwd": "/work", "model": "m"}},
        {"type": "response_item", "payload": {"type": "message", "content": "hello"}},
        _raw_token_count(last=last, total=total),
    )
    lines = _reduced_lines(data, scrubber)
    assert len(lines) == 2
    assert lines[1] == {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "last_token_usage": {
                    "input_tokens": 19288,
                    "cached_input_tokens": 7040,
                    "cache_write_input_tokens": 0,
                    "output_tokens": 80,
                    "reasoning_output_tokens": 12,
                    "total_tokens": 19368,
                },
                "total_token_usage": {"input_tokens": 40000, "output_tokens": 90, "reasoning_output_tokens": 12},
                "model_context_window": 258400,
            },
        },
    }
    text = rf.reduce_rollout(data, scrubber) or ""
    for leaked in ("secret prompt text", "do things", "/work", "hello", "0.5"):
        assert leaked not in text


@pytest.mark.parametrize(("window", "kept"), [("abc", None), (0, None), (-5, None), (True, None), ("258400", 258400)])
def test_reduce_rollout_window_follows_driver_rule(window: object, kept: int | None) -> None:
    scrubber = Scrubber(home="/h", username="u", hostname="host")
    usage = {"input_tokens": 5, "output_tokens": 2, "reasoning_output_tokens": 0}
    data = _rollout_bytes(
        {"type": "session_meta", "payload": {"id": _RAW_THREAD}},
        _raw_token_count(last=usage, total=usage, window=window),
    )
    info = _reduced_lines(data, scrubber)[1]["payload"]["info"]  # type: ignore[index]
    assert info.get("model_context_window") == kept


def test_reduce_rollout_drops_null_info_and_keeps_order() -> None:
    scrubber = Scrubber(home="/h", username="u", hostname="host")
    first = {"input_tokens": 1, "output_tokens": 1, "reasoning_output_tokens": 0}
    second = {"input_tokens": 9, "output_tokens": 3, "reasoning_output_tokens": 1}
    data = _rollout_bytes(
        {"type": "session_meta", "payload": {"id": _RAW_THREAD}},
        _raw_token_count(last=first, total=first),
        {"type": "event_msg", "payload": {"type": "token_count", "info": None}},
        _raw_token_count(last=second, total=second),
    )
    lines = _reduced_lines(data, scrubber)
    assert len(lines) == 3
    usages = [line["payload"]["info"]["last_token_usage"] for line in lines[1:]]  # type: ignore[index]
    assert usages == [first, second]


@pytest.mark.parametrize(
    "objs",
    [
        [],
        [{"type": "session_meta", "payload": {"id": _RAW_THREAD}}],
        [
            {"type": "session_meta", "payload": {"id": _RAW_THREAD}},
            {"type": "event_msg", "payload": {"type": "token_count", "info": None}},
        ],
        [{"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 1}}}}],
    ],
)
def test_reduce_rollout_without_session_or_usable_token_count_gives_none(objs: list[object]) -> None:
    scrubber = Scrubber(home="/h", username="u", hostname="host")
    assert rf.reduce_rollout(_rollout_bytes(*objs), scrubber) is None


def test_reduce_rollout_skips_malformed_lines() -> None:
    scrubber = Scrubber(home="/h", username="u", hostname="host")
    usage = {"input_tokens": 5, "output_tokens": 2, "reasoning_output_tokens": 0}
    data = (
        _rollout_bytes({"type": "session_meta", "payload": {"id": _RAW_THREAD}})
        + b"not json\n[1, 2]\n"
        + _rollout_bytes(_raw_token_count(last=usage, total=usage))
    )
    assert len(_reduced_lines(data, scrubber)) == 2


_USAGE = {"input_tokens": 10, "output_tokens": 2, "reasoning_output_tokens": 1}
_META = {"type": "session_meta", "payload": {"id": _RAW_THREAD}}


def _scrubber() -> Scrubber:
    return Scrubber(home="/h", username="u", hostname="host")


def test_reduce_rollout_ignores_unterminated_last_line() -> None:
    earlier = {"input_tokens": 3, "output_tokens": 1, "reasoning_output_tokens": 0}
    data = _rollout_bytes(_META, _raw_token_count(last=earlier, total=earlier)) + json.dumps(
        _raw_token_count(last=_USAGE, total=_USAGE)
    ).encode("utf-8")
    lines = _reduced_lines(data, _scrubber())
    assert len(lines) == 2
    assert lines[1]["payload"]["info"]["last_token_usage"] == earlier  # type: ignore[index]


def test_reduce_rollout_only_unterminated_token_count_gives_none() -> None:
    data = _rollout_bytes(_META) + json.dumps(_raw_token_count(last=_USAGE, total=_USAGE)).encode("utf-8")
    assert rf.reduce_rollout(data, _scrubber()) is None


def test_reduce_rollout_session_meta_must_be_first_line() -> None:
    data = _rollout_bytes({"type": "turn_context", "payload": {}}, _META, _raw_token_count(last=_USAGE, total=_USAGE))
    assert rf.reduce_rollout(data, _scrubber()) is None


def test_reduce_rollout_session_meta_must_match_requested_id() -> None:
    data = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    other = "0199a213-81c0-7800-8aa1-bbab2a035a03"
    assert rf.reduce_rollout(data, _scrubber(), session_id=other) is None
    assert rf.reduce_rollout(data, _scrubber(), session_id=_RAW_THREAD.upper()) is not None


@pytest.mark.parametrize("missing", ["input_tokens", "output_tokens", "reasoning_output_tokens"])
def test_reduce_rollout_drops_token_count_missing_required_counter(missing: str) -> None:
    good = {"input_tokens": 3, "output_tokens": 1, "reasoning_output_tokens": 0}
    bad = {k: v for k, v in _USAGE.items() if k != missing}
    data = _rollout_bytes(_META, _raw_token_count(last=good, total=good), _raw_token_count(last=bad, total=bad))
    lines = _reduced_lines(data, _scrubber())
    assert len(lines) == 2
    assert lines[1]["payload"]["info"]["last_token_usage"] == good  # type: ignore[index]


def test_reduce_rollout_drops_negative_context_and_non_integer_counters() -> None:
    good = {"input_tokens": 3, "output_tokens": 1, "reasoning_output_tokens": 0}
    negative = {"input_tokens": 1, "output_tokens": 1, "reasoning_output_tokens": 5}
    text_counter = {"input_tokens": "9", "output_tokens": 1, "reasoning_output_tokens": 0}
    data = _rollout_bytes(
        _META,
        _raw_token_count(last=good, total=good),
        _raw_token_count(last=negative, total=negative),
        _raw_token_count(last=text_counter, total=text_counter),
    )
    assert len(_reduced_lines(_rollout_bytes(*[json.loads(x) for x in data.decode().splitlines()]), _scrubber())) == 2


@pytest.mark.parametrize(
    "objs",
    [
        [_META, _raw_token_count(last=_USAGE, total=_USAGE)],
        [_META, _raw_token_count(last=_USAGE, total=_USAGE, window="1000")],
        [_META, _raw_token_count(last=_USAGE, total=_USAGE, window=0)],
        [
            _META,
            _raw_token_count(last=_USAGE, total=_USAGE),
            _raw_token_count(last={"input_tokens": 1}, total=_USAGE),
            {"type": "event_msg", "payload": {"type": "token_count", "info": None}},
        ],
        [
            _META,
            _raw_token_count(last=_USAGE, total=_USAGE),
            _raw_token_count(last={"input_tokens": 1, "output_tokens": 1, "reasoning_output_tokens": 9}, total=_USAGE),
        ],
    ],
)
def test_reduced_rollout_gives_same_context_as_source_through_driver(objs: list[object]) -> None:
    from coding_agent_cli._drivers.codex import _context_from_rollout

    scrubber = _scrubber()
    source = _rollout_bytes(*objs)
    reduced = rf.reduce_rollout(source, scrubber, session_id=_RAW_THREAD)
    assert reduced is not None
    expected = _context_from_rollout(source, _RAW_THREAD)
    assert expected is not None
    assert _context_from_rollout(reduced.encode("utf-8"), scrubber.map_id(_RAW_THREAD)) == expected


def test_checked_rollout_returns_reduced_text_that_matches_source() -> None:
    scrubber = _scrubber()
    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    text = rf.checked_rollout(source, _RAW_THREAD, scrubber)
    assert text == rf.reduce_rollout(source, scrubber, session_id=_RAW_THREAD)


def test_checked_rollout_raises_without_usable_context() -> None:
    source = _rollout_bytes(_META, {"type": "event_msg", "payload": {"type": "token_count", "info": None}})
    with pytest.raises(ValueError):
        rf.checked_rollout(source, _RAW_THREAD, _scrubber())


# --- record_cli rollout gate, with fakes ---

_COMPLETED_STDOUT = (
    json.dumps({"type": "thread.started", "thread_id": _RAW_THREAD})
    + "\n"
    + json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 2}})
    + "\n"
)
_FAILED_STDOUT = (
    json.dumps({"type": "thread.started", "thread_id": _RAW_THREAD})
    + "\n"
    + json.dumps({"type": "turn.failed", "error": {"message": "boom"}})
    + "\n"
)


class _FakeCodex:
    rollouts: dict[str, bytes] = {}

    def _post_exit_read_back(self, req: object, session_id: str | None) -> dict[Path, bytes]:
        data = self.rollouts.get(session_id or "")
        return {} if data is None else {Path("/codex/rollout.jsonl"): data}


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout_by_scenario: dict[str, str], rollout: bytes | None
) -> Path:
    out_root = tmp_path / "recorded"
    monkeypatch.setattr(rf, "RECORDED_ROOT", out_root)
    monkeypatch.setattr(rf, "_get_cli_version", lambda cli: ("9.9.9", "codex-cli 9.9.9"))
    monkeypatch.setattr(rf, "_make_throwaway_repo", lambda parent, name: (parent / name).resolve())
    fake = type("Fake", (_FakeCodex,), {"rollouts": {} if rollout is None else {_RAW_THREAD: rollout}})
    monkeypatch.setattr(rf, "CodexDriver", fake)

    def fake_run_capture(**kwargs: object) -> rf.RawCapture:
        scenario = str(kwargs["scenario"])
        raw_dir = kwargs["raw_dir"]
        assert isinstance(raw_dir, Path)
        stdout_path = raw_dir / f"{scenario}.stdout.jsonl"
        stderr_path = raw_dir / f"{scenario}.stderr.txt"
        stdout_path.write_text(stdout_by_scenario[scenario], encoding="utf-8")
        stderr_path.write_text("", encoding="utf-8")
        return rf.RawCapture(
            cli="codex",
            version="9.9.9",
            version_output="codex-cli 9.9.9",
            scenario=scenario,
            argv_redacted=["codex"],
            cwd=str(kwargs["cwd"]),
            raw_dir=raw_dir,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            returncode=0,
            timed_out=False,
            cancelled=False,
            extra_literals=[],
        )

    monkeypatch.setattr(rf, "_run_capture", fake_run_capture)
    return out_root / "codex" / "9.9.9"


def test_record_cli_writes_checked_rollout_for_completed_turn(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from coding_agent_cli._drivers.codex import _context_from_rollout

    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    out_dir = _install_fakes(monkeypatch, tmp_path, {"plain": _COMPLETED_STDOUT}, source)
    assert rf.record_cli("codex", ["plain"]) == out_dir
    stdout = json.loads((out_dir / "plain.stdout.jsonl").read_text(encoding="utf-8").splitlines()[0])
    rollout = (out_dir / "plain.rollout.jsonl").read_bytes()
    assert _context_from_rollout(rollout, stdout["thread_id"]) == _context_from_rollout(source, _RAW_THREAD)


@pytest.mark.parametrize(
    "rollout",
    [
        None,
        _rollout_bytes(_META, {"type": "event_msg", "payload": {"type": "token_count", "info": None}}),
        _rollout_bytes(_META, _raw_token_count(last={"input_tokens": 1}, total=_USAGE)),
        _rollout_bytes({"type": "turn_context", "payload": {}}, _META, _raw_token_count(last=_USAGE, total=_USAGE)),
    ],
)
def test_record_cli_raises_before_writing_when_completed_turn_has_no_usable_rollout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, rollout: bytes | None
) -> None:
    out_dir = _install_fakes(monkeypatch, tmp_path, {"plain": _COMPLETED_STDOUT}, rollout)
    out_dir.mkdir(parents=True)
    old = out_dir / "plain.stdout.jsonl"
    old.write_text("old\n", encoding="utf-8")
    stale = out_dir / "plain.rollout.jsonl"
    stale.write_text("stale\n", encoding="utf-8")

    with pytest.raises(RuntimeError) as excinfo:
        rf.record_cli("codex", ["plain"])

    assert "plain" in str(excinfo.value)
    assert _RAW_THREAD not in str(excinfo.value)
    assert old.read_text(encoding="utf-8") == "old\n"
    assert stale.read_text(encoding="utf-8") == "stale\n"
    assert sorted(p.name for p in out_dir.iterdir()) == ["plain.rollout.jsonl", "plain.stdout.jsonl"]


def test_record_cli_failure_creates_no_output_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out_dir = _install_fakes(monkeypatch, tmp_path, {"plain": _COMPLETED_STDOUT}, None)
    with pytest.raises(RuntimeError):
        rf.record_cli("codex", ["plain"])
    assert not out_dir.exists()


def test_record_cli_removes_stale_rollout_for_scenario_without_rollout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    out_dir = _install_fakes(monkeypatch, tmp_path, {"plain": _COMPLETED_STDOUT, "invalid_model": _FAILED_STDOUT}, None)
    monkeypatch.setattr(_FakeCodex, "rollouts", {})
    fake = type("Fake", (_FakeCodex,), {"rollouts": {}})

    def read_back(self: object, req: object, session_id: str | None) -> dict[Path, bytes]:
        cwd = getattr(req, "cwd", None)
        return {Path("/c/r.jsonl"): source} if cwd is not None and Path(cwd).name == "plain" else {}

    fake._post_exit_read_back = read_back  # type: ignore[method-assign,assignment]
    monkeypatch.setattr(rf, "CodexDriver", fake)
    out_dir.mkdir(parents=True)
    stale = out_dir / "invalid_model.rollout.jsonl"
    stale.write_text("stale\n", encoding="utf-8")

    rf.record_cli("codex", ["plain", "invalid_model"])

    assert not stale.exists()
    assert (out_dir / "plain.rollout.jsonl").exists()
    assert (out_dir / "invalid_model.stdout.jsonl").exists()


def test_record_cli_does_not_require_rollout_without_turn_completed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out_dir = _install_fakes(monkeypatch, tmp_path, {"invalid_model": _FAILED_STDOUT}, None)
    rf.record_cli("codex", ["invalid_model"])
    assert (out_dir / "invalid_model.stdout.jsonl").exists()
    assert not (out_dir / "invalid_model.rollout.jsonl").exists()


def _mismatching_reduce(data: bytes, scrubber: Scrubber, *, session_id: str | None = None) -> str | None:
    other = {"input_tokens": 99, "output_tokens": 1, "reasoning_output_tokens": 0}
    lines = [
        {"type": "session_meta", "payload": {"id": scrubber.map_id(session_id or _RAW_THREAD)}},
        _raw_token_count(last=other, total=other),
    ]
    return "".join(json.dumps(line) + "\n" for line in lines)


def test_checked_rollout_distinguishes_missing_evidence_from_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    no_evidence = _rollout_bytes(_META, {"type": "event_msg", "payload": {"type": "token_count", "info": None}})
    with pytest.raises(rf.NoRolloutEvidence):
        rf.checked_rollout(no_evidence, _RAW_THREAD, _scrubber())

    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    monkeypatch.setattr(rf, "reduce_rollout", _mismatching_reduce)
    with pytest.raises(rf.RolloutMismatch):
        rf.checked_rollout(source, _RAW_THREAD, _scrubber())


@pytest.mark.parametrize("stdout", [_COMPLETED_STDOUT, _FAILED_STDOUT])
def test_record_cli_mismatch_raises_for_every_scenario_and_touches_no_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout: str
) -> None:
    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    out_dir = _install_fakes(monkeypatch, tmp_path, {"invalid_model": stdout}, source)
    monkeypatch.setattr(rf, "reduce_rollout", _mismatching_reduce)
    out_dir.mkdir(parents=True)
    old_stdout = out_dir / "invalid_model.stdout.jsonl"
    old_stdout.write_text("old\n", encoding="utf-8")
    old_rollout = out_dir / "invalid_model.rollout.jsonl"
    old_rollout.write_text("old rollout\n", encoding="utf-8")

    with pytest.raises(RuntimeError) as excinfo:
        rf.record_cli("codex", ["invalid_model"])

    message = str(excinfo.value)
    assert "invalid_model" in message
    assert _RAW_THREAD not in message
    assert "99" not in message
    assert old_stdout.read_text(encoding="utf-8") == "old\n"
    assert old_rollout.read_text(encoding="utf-8") == "old rollout\n"
    assert sorted(p.name for p in out_dir.iterdir()) == ["invalid_model.rollout.jsonl", "invalid_model.stdout.jsonl"]


def test_record_cli_unusable_rollout_without_turn_completed_still_continues(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    no_evidence = _rollout_bytes(_META, {"type": "event_msg", "payload": {"type": "token_count", "info": None}})
    out_dir = _install_fakes(monkeypatch, tmp_path, {"invalid_model": _FAILED_STDOUT}, no_evidence)
    out_dir.mkdir(parents=True)
    stale = out_dir / "invalid_model.rollout.jsonl"
    stale.write_text("stale\n", encoding="utf-8")

    rf.record_cli("codex", ["invalid_model"])

    assert not stale.exists()
    assert (out_dir / "invalid_model.stdout.jsonl").exists()


def _reduce_to_none(data: bytes, scrubber: Scrubber, *, session_id: str | None = None) -> str | None:
    return None


def test_checked_rollout_raises_mismatch_when_source_has_context_but_reduction_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    monkeypatch.setattr(rf, "reduce_rollout", _reduce_to_none)
    with pytest.raises(rf.RolloutMismatch):
        rf.checked_rollout(source, _RAW_THREAD, _scrubber())


def test_checked_rollout_raises_no_evidence_only_when_source_has_no_context(monkeypatch: pytest.MonkeyPatch) -> None:
    no_context = _rollout_bytes(_META, {"type": "event_msg", "payload": {"type": "token_count", "info": None}})
    monkeypatch.setattr(rf, "reduce_rollout", _reduce_to_none)
    with pytest.raises(rf.NoRolloutEvidence):
        rf.checked_rollout(no_context, _RAW_THREAD, _scrubber())


def test_record_cli_reduction_none_with_source_context_raises_and_touches_no_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = _rollout_bytes(_META, _raw_token_count(last=_USAGE, total=_USAGE))
    out_dir = _install_fakes(monkeypatch, tmp_path, {"invalid_model": _FAILED_STDOUT}, source)
    monkeypatch.setattr(rf, "reduce_rollout", _reduce_to_none)
    out_dir.mkdir(parents=True)
    old_stdout = out_dir / "invalid_model.stdout.jsonl"
    old_stdout.write_text("old\n", encoding="utf-8")
    old_rollout = out_dir / "invalid_model.rollout.jsonl"
    old_rollout.write_text("old rollout\n", encoding="utf-8")

    with pytest.raises(RuntimeError) as excinfo:
        rf.record_cli("codex", ["invalid_model"])

    assert "invalid_model" in str(excinfo.value)
    assert _RAW_THREAD not in str(excinfo.value)
    assert old_stdout.read_text(encoding="utf-8") == "old\n"
    assert old_rollout.read_text(encoding="utf-8") == "old rollout\n"
    assert sorted(p.name for p in out_dir.iterdir()) == ["invalid_model.rollout.jsonl", "invalid_model.stdout.jsonl"]
