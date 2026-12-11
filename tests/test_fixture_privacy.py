"""Privacy gate and unit tests for recorded CLI fixtures and the scrubber."""

from __future__ import annotations

import getpass
import json
import re
import socket
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
RECORDED_DIR = REPO_ROOT / "tests" / "fixtures" / "recorded"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.scrub_fixtures import REQUEST_ID_LABELED_RE, Scrubber  # noqa: E402

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{8,}"),
    re.compile(r"gho_[A-Za-z0-9]{8,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{8,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{8,}"),
)
CONFIG_LEAK_PATTERNS = (
    "/home/scrubbed/.",
    "<location>",
    "<available_skills",
    "SKILL.md",
    "plugins/cache",
    ".nvm/",
)
_OPTIONAL_QUOTE = r"""(?:\\*["'])?"""
NETWORK_ID_LEAK_PATTERNS = (
    re.compile(rf"cf-ray{_OPTIONAL_QUOTE}\s*[:=]\s*{_OPTIONAL_QUOTE}(?!<REDACTED_RAY>)[0-9A-Za-z]", re.IGNORECASE),
    re.compile(r"\b[0-9a-f]{16}-[A-Z]{3}\b"),
    re.compile(r"\breq_[A-Za-z0-9]{16,}"),
    REQUEST_ID_LABELED_RE,
)
MAX_JSON_STRING_BYTES = 8192
MAX_HOOK_OUTPUT_CHARS = 64
GENERIC_NAMES = frozenset({"user", "root", "admin", "test", "localhost"})


def _check_text_for_leaks(
    text: str,
    *,
    username: str,
    home: str,
    hostname: str,
    label: str,
) -> list[str]:
    """Return a list of privacy and user-config leak descriptions found in ``text``."""
    leaks: list[str] = []
    # Skip values shorter than 3 chars or generic system names to avoid false positives.
    if len(home) >= 3 and home in text:
        leaks.append(f"{label}: contains home path")
    if len(username) >= 3 and username.lower() not in GENERIC_NAMES and username in text:
        leaks.append(f"{label}: contains username")
    if len(hostname) >= 3 and hostname.lower() not in GENERIC_NAMES and hostname in text:
        leaks.append(f"{label}: contains hostname")
    for match in EMAIL_RE.finditer(text):
        email = match.group(0)
        if not email.endswith("@example.invalid"):
            leaks.append(f"{label}: contains email {email!r}")
    for pattern in SECRET_PATTERNS:
        if pattern.search(text):
            leaks.append(f"{label}: matches secret pattern {pattern.pattern}")
    for marker in CONFIG_LEAK_PATTERNS:
        if marker in text:
            leaks.append(f"{label}: contains config marker {marker!r}")
    for pattern in NETWORK_ID_LEAK_PATTERNS:
        if pattern.search(text):
            leaks.append(f"{label}: matches network id pattern {pattern.pattern}")
    return leaks


def _walk_json_strings(value: Any, *, path: str = "$") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            found.extend(_walk_json_strings(v, path=f"{path}.{k}"))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            found.extend(_walk_json_strings(item, path=f"{path}[{idx}]"))
    elif isinstance(value, str):
        found.append((path, value))
    return found


def _check_jsonl_for_config_leaks(text: str, *, label: str) -> list[str]:
    """Check JSONL records for oversized strings and un-scrubbed hook_response payloads."""
    leaks: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("subtype") == "hook_response":
            for field in ("output", "stdout"):
                val = obj.get(field)
                if isinstance(val, str) and len(val) > MAX_HOOK_OUTPUT_CHARS:
                    leaks.append(f"{label}:{lineno}: hook_response.{field} exceeds {MAX_HOOK_OUTPUT_CHARS} chars")
        for json_path, s in _walk_json_strings(obj):
            if len(s.encode("utf-8")) > MAX_JSON_STRING_BYTES:
                leaks.append(f"{label}:{lineno}: string at {json_path} exceeds {MAX_JSON_STRING_BYTES} bytes")
    return leaks


def test_scrubber_removes_planted_values_from_json() -> None:
    scrubber = Scrubber(
        home="/home/alice",
        username="alice",
        hostname="workstation-99",
        cwds=("/tmp/cac-repo-1234",),
    )
    payload = {
        "type": "assistant",
        "cwd": "/tmp/cac-repo-1234",
        "path": "/home/alice/.config/tool.json",
        "host": "workstation-99",
        "author": "alice",
        "email": "alice@corp.example.com",
        "api_key": "super-secret-value",
        "apiKey": "another-secret",
        "token": "tok-1234567890",
        "authorization": "Bearer abcdefghijklmnop",
        "password": "pw",
        "secret": "sec",
        "note": "key sk-proj-1234567890abcdef and ghp_1234567890abcdef",
        "usage": {"input_tokens": 42, "output_tokens": 7},
    }
    scrubbed = scrubber.scrub_value(payload)
    serialized = json.dumps(scrubbed)

    assert "alice" not in serialized
    assert "/home/alice" not in serialized
    assert "/home/scrubbed/." not in serialized
    assert "workstation-99" not in serialized
    assert "alice@corp.example.com" not in serialized
    assert "sk-proj-" not in serialized
    assert "ghp_" not in serialized
    assert "super-secret-value" not in serialized
    assert "another-secret" not in serialized
    assert "tok-1234567890" not in serialized
    assert "abcdefghijklmnop" not in serialized
    assert scrubbed["cwd"] == "/work/repo"
    assert scrubbed["usage"] == {"input_tokens": 42, "output_tokens": 7}


def test_scrubber_redacts_nested_objects_and_arrays_under_secret_keys() -> None:
    scrubber = Scrubber(home="/home/alice", username="alice", hostname="workstation-99")
    payload = {
        "secret": {"value": "private-credential"},
        "api_key": ["private-key-1", {"nested": "private-key-2"}],
        "authorization": {"scheme": "Bearer", "credentials": "raw-cred"},
        "password": 987654,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }
    scrubbed = scrubber.scrub_value(payload)
    serialized = json.dumps(scrubbed)

    assert "private-credential" not in serialized
    assert "private-key-1" not in serialized
    assert "private-key-2" not in serialized
    assert "raw-cred" not in serialized
    assert "987654" not in serialized
    assert scrubbed["secret"] == "<REDACTED_SECRET>"
    assert scrubbed["api_key"] == "<REDACTED_SECRET>"
    assert scrubbed["authorization"] == "<REDACTED_SECRET>"
    assert scrubbed["password"] == "<REDACTED_SECRET>"
    assert scrubbed["usage"] == {"input_tokens": 10, "output_tokens": 5}


def test_scrubber_removes_user_config_fields_and_paths() -> None:
    scrubber = Scrubber(home="/home/alice", username="alice", hostname="workstation-99")
    init_event = {
        "type": "system",
        "subtype": "init",
        "skills": ["personal-skill", "refract:brainstorming"],
        "slash_commands": ["personal-cmd"],
        "plugins": [{"name": "my-plugin", "path": "/home/alice/.claude/plugins/cache/org/my-plugin/1.0"}],
        "mcp_servers": [{"name": "private-mcp", "status": "connected"}],
        "agents": ["custom-agent"],
        "memory_paths": {"auto": "/home/alice/.claude/projects/foo/memory/"},
    }
    scrubbed_init = scrubber.scrub_value(init_event)
    assert scrubbed_init["skills"] == []
    assert scrubbed_init["slash_commands"] == []
    assert scrubbed_init["plugins"] == []
    assert scrubbed_init["mcp_servers"] == []
    assert scrubbed_init["agents"] == []
    assert "/home/scrubbed/." not in json.dumps(scrubbed_init)
    assert "plugins/cache" not in json.dumps(scrubbed_init)

    hook_event = {
        "type": "system",
        "subtype": "hook_response",
        "output": "long private hook instructions " * 20,
        "stdout": "long private hook stdout " * 20,
    }
    scrubbed_hook = scrubber.scrub_value(hook_event)
    assert len(scrubbed_hook["output"]) <= MAX_HOOK_OUTPUT_CHARS
    assert len(scrubbed_hook["stdout"]) <= MAX_HOOK_OUTPUT_CHARS

    pi_msg = {
        "type": "message_start",
        "message": {
            "role": "developer",
            "systemPrompt": (
                "You are a helpful assistant.\n"
                "<available_skills><location>/home/alice/.pi/SKILL.md</location></available_skills>"
            ),
            "sections": [{"title": "Skills", "content": "<location>/home/alice/.agents/skills/x/SKILL.md</location>"}],
            "tools": [{"name": "codemode", "description": "Read /home/alice/.nvm/versions/node/v24/docs/codemode.md"}],
        },
    }
    scrubbed_pi = scrubber.scrub_value(pi_msg)
    pi_text = json.dumps(scrubbed_pi)
    assert "<location>" not in pi_text
    assert "<available_skills" not in pi_text
    assert "SKILL.md" not in pi_text
    assert ".nvm/" not in pi_text
    assert "/home/scrubbed/." not in pi_text
    assert scrubbed_pi["message"]["systemPrompt"] == "<scrubbed:system-prompt>"
    assert scrubbed_pi["message"]["sections"] == []

    oversized = {"type": "other", "blob": "x" * (MAX_JSON_STRING_BYTES + 500)}
    scrubbed_big = scrubber.scrub_value(oversized)
    assert len(scrubbed_big["blob"].encode("utf-8")) <= MAX_JSON_STRING_BYTES


def test_scrubber_removes_planted_values_from_stderr() -> None:
    scrubber = Scrubber(
        home="/home/alice",
        username="alice",
        hostname="workstation-99",
        cwds=("/tmp/cac-repo-1234",),
    )
    stderr = (
        "Error in /tmp/cac-repo-1234 for alice@workstation-99 "
        "(/home/alice/.local/bin/cli) email bob@acme.org key sk-ant-1234567890ab"
    )
    scrubbed = scrubber.scrub_text(stderr)

    assert "alice" not in scrubbed
    assert "/home/alice" not in scrubbed
    assert "/home/scrubbed/." not in scrubbed
    assert "workstation-99" not in scrubbed
    assert "/tmp/cac-repo-1234" not in scrubbed
    assert "bob@acme.org" not in scrubbed
    assert "sk-ant-" not in scrubbed
    assert "/work/repo" in scrubbed


_RAW_RAY = "0123456789abcdef-XYZ"
_RAW_REQUEST_ID = "req_0123456789abcdef0123456789abcdef"
_PROVIDER_ERROR = (
    "unexpected status 401 Unauthorized: Missing bearer or basic authentication in header, "
    "url: https://api.openai.com/v1/responses, cf-ray: {ray}, request id: {req}"
)


def _scrubber() -> Scrubber:
    return Scrubber(home="/home/alice", username="alice", hostname="workstation-99")


def test_scrubber_redacts_cloudflare_ray_and_provider_request_ids_in_text() -> None:
    scrubbed = _scrubber().scrub_text(_PROVIDER_ERROR.format(ray=_RAW_RAY, req=_RAW_REQUEST_ID))

    assert scrubbed == _PROVIDER_ERROR.format(ray="<REDACTED_RAY>", req="<REDACTED_REQUEST_ID>")


def test_scrubber_redacts_ray_and_request_ids_inside_json_strings() -> None:
    line = json.dumps({"type": "error", "message": _PROVIDER_ERROR.format(ray=_RAW_RAY, req=_RAW_REQUEST_ID)})
    scrubbed = _scrubber().scrub_jsonl_line(line + "\n")

    assert _RAW_RAY not in scrubbed
    assert _RAW_REQUEST_ID not in scrubbed
    assert json.loads(scrubbed)["message"] == _PROVIDER_ERROR.format(ray="<REDACTED_RAY>", req="<REDACTED_REQUEST_ID>")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("CF-RAY: 0123456789abcdef", "CF-RAY: <REDACTED_RAY>"),
        ("seen ray 0123456789abcdef-XYZ here", "seen ray <REDACTED_RAY> here"),
        ("request_id=abcDEF0123456789xyz", "request_id=<REDACTED_REQUEST_ID>"),
        ("Request ID: 123e4567-e89b-12d3-a456-426614174000", "Request ID: <REDACTED_REQUEST_ID>"),
        ("failed req_011CVabcdefghijklmnop done", "failed <REDACTED_REQUEST_ID> done"),
    ],
)
def test_scrubber_redacts_other_ray_and_request_id_shapes(raw: str, expected: str) -> None:
    assert _scrubber().scrub_text(raw) == expected


def test_scrubber_keeps_text_without_ray_or_request_ids() -> None:
    text = "request id: id-0018 and ray tracing of 12 requests, ref req_1"
    assert _scrubber().scrub_text(text) == text


def test_privacy_gate_catches_planted_ray_and_request_ids() -> None:
    for planted in (
        f"cf-ray: {_RAW_RAY}",
        f"seen {_RAW_RAY}",
        f"request id: {_RAW_REQUEST_ID}",
        f"id {_RAW_REQUEST_ID}",
    ):
        leaks = _check_text_for_leaks(planted, username="alice", home="/home/alice", hostname="myhost", label="p")
        assert leaks, planted
    clean = _PROVIDER_ERROR.format(ray="<REDACTED_RAY>", req="<REDACTED_REQUEST_ID>")
    assert not _check_text_for_leaks(clean, username="alice", home="/home/alice", hostname="myhost", label="p")


_HEADER_CASES = (
    ("cf-ray", "0123456789abcdef", "<REDACTED_RAY>"),
    ("CF-Ray", "0123456789abcdef-XYZ", "<REDACTED_RAY>"),
    ("x-request-id", "abc123def456ghi789jkl012", "<REDACTED_REQUEST_ID>"),
    ("X-Request-Id", "abc123def456ghi789jkl012", "<REDACTED_REQUEST_ID>"),
)


def _header_forms(name: str, value: str) -> dict[str, str]:
    return {
        "plain_json": f'{{"{name}": "{value}"}}',
        "escaped_json": json.dumps(f'{{"{name}": "{value}"}}')[1:-1],
        "single_quoted": f"{{'{name}': '{value}'}}",
    }


@pytest.mark.parametrize(("name", "value", "placeholder"), _HEADER_CASES)
@pytest.mark.parametrize("form", ["plain_json", "escaped_json", "single_quoted"])
def test_scrubber_redacts_header_values_in_json_forms(name: str, value: str, placeholder: str, form: str) -> None:
    raw = _header_forms(name, value)[form]
    scrubbed = _scrubber().scrub_text(raw)

    assert value not in scrubbed
    assert placeholder in scrubbed
    assert name in scrubbed


@pytest.mark.parametrize(("name", "value", "placeholder"), _HEADER_CASES)
def test_scrubber_redacts_header_values_by_key_and_inside_json_strings(name: str, value: str, placeholder: str) -> None:
    scrubber = _scrubber()
    assert scrubber.scrub_value({name: value}) == {name: placeholder}

    nested = json.dumps({"type": "error", "headers": {name: value}, "body": f'{{"{name}": "{value}"}}'})
    scrubbed = scrubber.scrub_jsonl_line(nested + "\n")
    assert value not in scrubbed
    assert json.loads(scrubbed)["headers"] == {name: placeholder}


@pytest.mark.parametrize(("name", "value", "placeholder"), _HEADER_CASES)
@pytest.mark.parametrize("form", ["plain_json", "escaped_json", "single_quoted"])
def test_privacy_gate_catches_header_values_in_json_forms(name: str, value: str, placeholder: str, form: str) -> None:
    kwargs = {"username": "alice", "home": "/home/alice", "hostname": "myhost", "label": "p"}
    assert _check_text_for_leaks(_header_forms(name, value)[form], **kwargs)
    clean = _header_forms(name, placeholder)[form]
    assert not _check_text_for_leaks(clean, **kwargs)


_SHORT_ID_FORMS = {
    "text_colon": ("request id: {v}", "request id: <REDACTED_REQUEST_ID>"),
    "text_equals": ("request_id={v}", "request_id=<REDACTED_REQUEST_ID>"),
    "plain_json": ('{{"x-request-id": "{v}"}}', '{{"x-request-id": "<REDACTED_REQUEST_ID>"}}'),
    "plain_json_request_id": ('{{"request_id": "{v}"}}', '{{"request_id": "<REDACTED_REQUEST_ID>"}}'),
    "escaped_json": (r"{{\"x-request-id\": \"{v}\"}}", r"{{\"x-request-id\": \"<REDACTED_REQUEST_ID>\"}}"),
    "single_quoted": ("{{'x-request-id': '{v}'}}", "{{'x-request-id': '<REDACTED_REQUEST_ID>'}}"),
    "text_quoted": ('request id: "{v}"', 'request id: "<REDACTED_REQUEST_ID>"'),
    "text_equals_quoted": ('request_id="{v}"', 'request_id="<REDACTED_REQUEST_ID>"'),
    "text_single_quoted": ("request id: '{v}'", "request id: '<REDACTED_REQUEST_ID>'"),
    "text_in_json_string": (
        r'{{"message": "failed, request id: \"{v}\" end"}}',
        r'{{"message": "failed, request id: \"<REDACTED_REQUEST_ID>\" end"}}',
    ),
}


_SHORT_ID_VALUES = ["abc123", "a", "x9", "true-abc123", "id-1234-abc123"]


@pytest.mark.parametrize("value", _SHORT_ID_VALUES)
@pytest.mark.parametrize("form", list(_SHORT_ID_FORMS))
def test_scrubber_redacts_short_labeled_request_ids(value: str, form: str) -> None:
    template, expected = _SHORT_ID_FORMS[form]
    assert _scrubber().scrub_text(template.format(v=value)) == expected.format()


@pytest.mark.parametrize("value", _SHORT_ID_VALUES)
@pytest.mark.parametrize("form", list(_SHORT_ID_FORMS))
def test_privacy_gate_catches_short_labeled_request_ids(value: str, form: str) -> None:
    template, expected = _SHORT_ID_FORMS[form]
    kwargs = {"username": "alice", "home": "/home/alice", "hostname": "myhost", "label": "p"}
    assert _check_text_for_leaks(template.format(v=value), **kwargs)
    assert not _check_text_for_leaks(expected.format(), **kwargs)


def test_privacy_gate_accepts_scrubbed_placeholder_uuid_request_id() -> None:
    text = '{"request_id": "00000000-0000-4000-8000-00000000000a"}'
    assert not _check_text_for_leaks(text, username="alice", home="/home/alice", hostname="myhost", label="p")


@pytest.mark.parametrize(
    "text",
    [
        "request id: id-0018",
        '{"request_id": "id-0018"}',
        '{"request_id": null}',
        "request id: <REDACTED_REQUEST_ID>",
        "the request id is missing",
    ],
)
def test_short_request_id_rule_keeps_placeholders_and_non_values(text: str) -> None:
    kwargs = {"username": "alice", "home": "/home/alice", "hostname": "myhost", "label": "p"}
    assert _scrubber().scrub_text(text) == text
    assert not _check_text_for_leaks(text, **kwargs)


_GATE_KWARGS = {"username": "alice", "home": "/home/alice", "hostname": "myhost", "label": "p"}

_COMMA_VALUE_FORMS = {
    "plain_json": ('{"x-request-id": "abc123, def456"}', '{"x-request-id": "<REDACTED_REQUEST_ID>"}'),
    "plain_json_request_id": ('{"request_id": "abc123, def456"}', '{"request_id": "<REDACTED_REQUEST_ID>"}'),
    "escaped_json": (r"{\"x-request-id\": \"abc123, def456\"}", r"{\"x-request-id\": \"<REDACTED_REQUEST_ID>\"}"),
    "single_quoted": ("{'x-request-id': 'abc123, def456'}", "{'x-request-id': '<REDACTED_REQUEST_ID>'}"),
    "text_quoted": ('request id: "abc123, def456" end', 'request id: "<REDACTED_REQUEST_ID>" end'),
    "text_single_quoted": ("request id: 'abc123, def456' end", "request id: '<REDACTED_REQUEST_ID>' end"),
    "text_in_json_string": (
        r'{"message": "failed, request id: \"abc123, def456\" end"}',
        r'{"message": "failed, request id: \"<REDACTED_REQUEST_ID>\" end"}',
    ),
    "unterminated_quote": ('{"x-request-id": "abc123', '{"x-request-id": "<REDACTED_REQUEST_ID>'),
}


@pytest.mark.parametrize("form", list(_COMMA_VALUE_FORMS))
def test_scrubber_redacts_whole_quoted_request_id_with_stop_characters(form: str) -> None:
    raw, expected = _COMMA_VALUE_FORMS[form]
    scrubbed = _scrubber().scrub_text(raw)

    assert scrubbed == expected
    assert "def456" not in scrubbed


@pytest.mark.parametrize("form", list(_COMMA_VALUE_FORMS))
def test_privacy_gate_catches_whole_quoted_request_id_with_stop_characters(form: str) -> None:
    raw, expected = _COMMA_VALUE_FORMS[form]
    assert _check_text_for_leaks(raw, **_GATE_KWARGS)
    assert not _check_text_for_leaks(expected, **_GATE_KWARGS)
    if form not in ("unterminated_quote", "text_quoted", "text_single_quoted", "text_in_json_string"):
        # The gate must flag a second token that follows a placeholder inside a closed quote.
        assert _check_text_for_leaks(
            expected.replace("<REDACTED_REQUEST_ID>", "<REDACTED_REQUEST_ID>, def456"), **_GATE_KWARGS
        )


_EXEMPT_COMPLETE_VALUES = [
    "<REDACTED_REQUEST_ID>",
    "id-0018",
    "null",
    "true",
    "false",
    "00000000-0000-4000-8000-feedbeef",
]


@pytest.mark.parametrize("value", _EXEMPT_COMPLETE_VALUES)
@pytest.mark.parametrize("form", list(_SHORT_ID_FORMS))
def test_exempt_complete_request_id_values_stay_unchanged(value: str, form: str) -> None:
    text = _SHORT_ID_FORMS[form][0].format(v=value)

    assert _scrubber().scrub_text(text) == text
    assert not _check_text_for_leaks(text, **_GATE_KWARGS)


@pytest.mark.parametrize(
    "text",
    [
        "request id:\nstatus: 401",
        "request id: \t \nstatus: 401",
        "request_id=\r\nstatus=401",
        "request id:\n  status: 401",
        '{"request_id":\n"status"}',
    ],
)
def test_empty_request_id_label_does_not_cross_a_line_break(text: str) -> None:
    assert _scrubber().scrub_text(text) == text
    assert not _check_text_for_leaks(text, **_GATE_KWARGS)


def test_request_id_separator_still_allows_spaces_and_tabs() -> None:
    raw = "request id\t:\t abc123 and request_id =  def456"
    expected = "request id\t:\t <REDACTED_REQUEST_ID> and request_id =  <REDACTED_REQUEST_ID>"

    assert _scrubber().scrub_text(raw) == expected
    assert _check_text_for_leaks(raw, **_GATE_KWARGS)
    assert not _check_text_for_leaks(expected, **_GATE_KWARGS)


_LABEL_ENDS_STRING_LINES = {
    "plain_json_colon": '{"message": "upstream failed, request id:", "status": 401}',
    "plain_json_equals": '{"message": "upstream failed, request_id=", "status": 401}',
    "plain_json_spaced": '{"message": "upstream failed, request id: ", "status": 401}',
    "escaped_json": r"{\"message\": \"upstream failed, request id:\", \"status\": 401}",
    "escaped_json_equals": r"{\"message\": \"upstream failed, request_id=\", \"status\": 401}",
    "single_quoted": "{'message': 'upstream failed, request id:', 'status': 401}",
}


@pytest.mark.parametrize("form", list(_LABEL_ENDS_STRING_LINES))
def test_scrubber_keeps_json_when_a_string_ends_with_the_request_id_label(form: str) -> None:
    line = _LABEL_ENDS_STRING_LINES[form]

    assert _scrubber().scrub_text(line) == line


@pytest.mark.parametrize("form", list(_LABEL_ENDS_STRING_LINES))
def test_privacy_gate_accepts_json_when_a_string_ends_with_the_request_id_label(form: str) -> None:
    assert not _check_text_for_leaks(_LABEL_ENDS_STRING_LINES[form], **_GATE_KWARGS)


def test_scrubber_keeps_parsed_json_valid_when_a_string_ends_with_the_request_id_label() -> None:
    line = _LABEL_ENDS_STRING_LINES["plain_json_colon"]

    assert json.loads(_scrubber().scrub_text(line)) == json.loads(line)


def test_privacy_gate_accepts_mapped_request_ids() -> None:
    kwargs = {"username": "alice", "home": "/home/alice", "hostname": "myhost", "label": "p"}
    for text in (
        '{"request_id": "id-0018"}',
        '{"request_id": "00000000-0000-4000-8000-00000000000a"}',
        '{"x-request-id": "id-0018"}',
    ):
        assert not _check_text_for_leaks(text, **kwargs), text


def test_scrubber_preserves_consistent_id_mapping_across_events() -> None:
    scrubber = Scrubber(home="/home/alice", username="alice", hostname="workstation-99")
    uuid_1 = "123e4567-e89b-12d3-a456-426614174000"
    uuid_2 = "987fcdeb-51a2-43d1-b789-426614174999"

    ev1 = scrubber.scrub_value({"type": "session", "session_id": uuid_1, "id": "toolu_abc123"})
    ev2 = scrubber.scrub_value({"type": "tool_result", "session_id": uuid_1, "tool_use_id": "toolu_abc123"})
    ev3 = scrubber.scrub_value({"type": "other", "thread_id": uuid_2})

    assert ev1["session_id"] != uuid_1
    assert ev1["session_id"] == ev2["session_id"]
    assert ev1["id"] != "toolu_abc123"
    assert ev1["id"] == ev2["tool_use_id"]
    assert ev3["thread_id"] != uuid_2
    assert ev3["thread_id"] != ev1["session_id"]


def test_privacy_gate_catches_planted_leaks_and_config_markers() -> None:
    leaks = _check_text_for_leaks(
        (
            "user alice at /home/alice on myhost.local bob@company.com sk-1234567890abcdef "
            "/home/scrubbed/.claude <location>x</location> <available_skills> SKILL.md "
            "plugins/cache/foo /usr/.nvm/node"
        ),
        username="alice",
        home="/home/alice",
        hostname="myhost.local",
        label="planted",
    )
    assert len(leaks) == 11

    jsonl_leaks = _check_jsonl_for_config_leaks(
        json.dumps({"type": "system", "subtype": "hook_response", "output": "x" * 200})
        + "\n"
        + json.dumps({"type": "other", "big": "y" * (MAX_JSON_STRING_BYTES + 1)}),
        label="planted.jsonl",
    )
    assert len(jsonl_leaks) == 2


def test_committed_recorded_fixtures_have_no_privacy_leaks() -> None:
    if not RECORDED_DIR.exists():
        pytest.skip("tests/fixtures/recorded does not exist yet")

    username = getpass.getuser()
    home = str(Path.home())
    hostname = socket.gethostname()

    fixture_files = sorted(p for p in RECORDED_DIR.rglob("*") if p.is_file() and p.name != "FINDINGS.md")
    all_leaks: list[str] = []
    for path in fixture_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(REPO_ROOT).as_posix()
        all_leaks.extend(_check_text_for_leaks(text, username=username, home=home, hostname=hostname, label=rel))
        if path.suffix == ".jsonl":
            all_leaks.extend(_check_jsonl_for_config_leaks(text, label=rel))

    assert not all_leaks, "Privacy leaks detected:\n" + "\n".join(all_leaks)
