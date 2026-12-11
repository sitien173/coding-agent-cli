"""The last UsageUpdated of a replayed run equals Result.usage for every recorded scenario."""

from __future__ import annotations

from pathlib import Path

import pytest

from coding_agent_cli._drivers.agy import AgyDriver
from coding_agent_cli._drivers.claude import ClaudeDriver
from coding_agent_cli._drivers.codex import CodexDriver
from coding_agent_cli._drivers.pi import PiDriver
from coding_agent_cli.driver import CliDriver
from coding_agent_cli.events import UsageUpdated
from coding_agent_cli.types import Request, Usage
from tests.replay import FIXTURES, replay

_SETS: tuple[tuple[str, str, type[CliDriver]], ...] = (
    ("claude", "2.1.296", ClaudeDriver),
    ("pi", "1.5.2", PiDriver),
    ("agy", "1.5.9", AgyDriver),
    ("codex", "0.169.0", CodexDriver),
    ("codex", "0.173.0", CodexDriver),
)
_CASES = [
    pytest.param(
        cli, version, path.name.removesuffix(".meta.json"), driver, id=f"{cli}-{path.name.removesuffix('.meta.json')}"
    )
    for cli, version, driver in _SETS
    for path in sorted((FIXTURES / cli / version).glob("*.meta.json"))
]


@pytest.mark.parametrize(("cli", "version", "scenario", "driver"), _CASES)
def test_last_usage_update_equals_result_usage(
    tmp_path: Path, cli: str, version: str, scenario: str, driver: type[CliDriver]
) -> None:
    parser = driver().parser(Request(driver=cli, prompt="hello", cwd=tmp_path))
    events, result = replay(parser, cli, version, scenario)
    updates = [event.usage for event in events if isinstance(event, UsageUpdated)]
    if updates:
        assert updates[-1] == result.usage
    else:
        assert result.usage == Usage()


def test_all_recorded_sets_are_discovered() -> None:
    assert {param.values[0] for param in _CASES} == {"claude", "pi", "agy", "codex"}
