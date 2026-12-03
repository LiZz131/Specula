"""The capability matrix in ``docs/agents/README.md`` agrees with the agent registry.

The matrix is written by hand (see ``docs/adr/0001-agent-traits-and-checked-matrix.md``).
This test checks only two things: the matrix has one column per registered
agent, and each agent trait that maps to a matrix row agrees with that row. The
other rows are reviewed by hand.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from specular.adapters.agents import AGENTS

README = Path(__file__).resolve().parents[3] / "docs" / "agents" / "README.md"

# Matrix column heading -> agent name.
COLUMNS = {
    "Claude Code": "claude-code",
    "Codex": "codex",
    "Copilot CLI": "copilot-cli",
    "Cursor CLI": "cursor-cli",
    "OpenCode": "opencode",
    "Pi": "pi",
    "Antigravity CLI": "agy",
}

# Agent trait -> the matrix row it decides. A trait missing here describes a
# mechanism, not a capability: config_profile, last_message_file,
# task_complete_yield, tlc_tool_json.
TRAIT_ROWS = {
    "native_compaction": "Native compaction",
    "quota_query": "Quota check",
    "stop_hook": "Stop gate",
    "sandbox": "Agent sandbox",
    "account_alias": "Account selection",
}

SUPPORTED, PARTIAL, UNSUPPORTED, PENDING = "✓", "◐", "✗", "…"


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def read_matrix() -> tuple[list[str], dict[str, list[str]]]:
    """The matrix's agent column headings, and each capability row's status symbols."""
    lines = README.read_text(encoding="utf-8").splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith("| Capability |"))
    headings = _cells(lines[start])[1:]
    rows: dict[str, list[str]] = {}
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        label, *cells = _cells(line)
        if label.startswith("**"):  # a group heading, such as **[Launch](#launch)**
            continue
        name = re.search(r"\[([^\]]+)\]\(#", label)
        assert name is not None, line
        # A cell is a status symbol, optionally followed by a footnote reference.
        rows[name.group(1)] = [cell[:1] for cell in cells]
    return headings, rows


def test_the_matrix_has_one_column_per_registered_agent() -> None:
    headings, _ = read_matrix()
    unknown = [heading for heading in headings if heading not in COLUMNS]
    assert not unknown, f"matrix columns not in COLUMNS: {unknown}"
    assert sorted(COLUMNS[heading] for heading in headings) == sorted(AGENTS)


def test_every_row_has_one_status_per_agent() -> None:
    headings, rows = read_matrix()
    for row, statuses in rows.items():
        assert len(statuses) == len(headings), row
        assert set(statuses) <= {SUPPORTED, PARTIAL, UNSUPPORTED, PENDING}, row


@pytest.mark.parametrize("trait", sorted(TRAIT_ROWS))
def test_a_mapped_trait_agrees_with_its_row(trait: str) -> None:
    headings, rows = read_matrix()
    row = TRAIT_ROWS[trait]
    for heading, status in zip(headings, rows[row], strict=True):
        value = getattr(AGENTS[COLUMNS[heading]].traits, trait)
        expected = {SUPPORTED, PARTIAL} if value else {UNSUPPORTED, PENDING}
        assert status in expected, f"{heading} / {row}: {status} but {trait}={value}"
