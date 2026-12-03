"""The agent template, ``src/specular/adapters/agents/_template.py``.

A new agent starts as a copy of the template (see ``docs/agents/adding-an-agent.md``),
so the template writes out every field of an agent spec, and the spec it builds
passes the conformance tests once it is registered.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from specular.adapters.agents import AGENTS, AgentSpec, AgentStream, AgentTraits, AgentUsage
from specular.adapters.agents import _template as template
from specular.adapters.utils import event_stream, usage

from . import test_agent_conformance as conformance

Record = dict[str, object]

# The template's example stream, in the shape of conformance.STREAMS.
STREAM: tuple[list[Record], Callable[[str], Record]] = (
    [{"type": "session", "id": "s1"}, {"type": "result", "status": "success"}],
    lambda text: {"type": "result", "status": "error", "error": text},
)


def _calls(name: str) -> list[ast.Call]:
    tree = ast.parse(Path(inspect.getfile(template)).read_text(encoding="utf-8"))
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
    ]


@pytest.mark.parametrize("cls", [AgentSpec, AgentTraits, AgentStream, AgentUsage], ids=lambda cls: cls.__name__)
def test_the_template_writes_out_every_field(cls: type) -> None:
    (call,) = _calls(cls.__name__)
    assert [keyword.arg for keyword in call.keywords] == [field.name for field in dataclasses.fields(cls)]


def test_the_template_is_not_registered() -> None:
    assert isinstance(template.SPEC, AgentSpec)
    assert template.SPEC.name not in AGENTS
    assert template.SPEC not in AGENTS.values()


@pytest.fixture
def registered(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Register the template's spec where the conformance tests and stream code look agents up."""
    spec = template.SPEC
    registry = {**AGENTS, spec.name: spec}
    by_any_name = {name: s for s in registry.values() for name in (s.name, *s.alternate_names)}
    for module in (conformance, event_stream, usage):
        monkeypatch.setattr(module, "AGENTS", registry)
    for module in (conformance, event_stream):
        monkeypatch.setattr(module, "find_agent", by_any_name.get)
    monkeypatch.setitem(conformance.STREAMS, spec.name, STREAM)
    yield spec.name


CONFORMANCE_TESTS = [
    function
    for name, function in vars(conformance).items()
    if name.startswith("test_") and inspect.isfunction(function)
]


@pytest.mark.parametrize("check", CONFORMANCE_TESTS, ids=lambda function: function.__name__)
def test_the_template_passes_the_conformance_tests(check: Callable[..., None], registered: str, tmp_path: Path) -> None:
    arguments = {"agent": registered, "tmp_path": tmp_path}
    check(**{name: arguments[name] for name in inspect.signature(check).parameters})
