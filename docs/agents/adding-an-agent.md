# Adding an agent

This page is for contributors who add support for a new agent CLI. A new agent needs:

1. **An agent spec**: one module in `src/specular/adapters/agents/`, copied from the template, and one entry in the agent registry.
2. **An adapter**: the program that runs the CLI, and its launch script.
3. **Tests**: the agent's entries in the registry tests, and the adapter's own tests.
4. **Docs**: one agent page from the [page template](_template.md), and one column in the [capability matrix](README.md#capability-matrix).

Shared code (the pipeline, the stream reader, usage and quota code) reads everything it needs to know about an agent from its agent spec. It does not compare agent names, and a unit test checks that it does not (`test_only_the_agent_modules_compare_agent_names` in `tests/unit/adapters/test_agents.py`). So a new agent should not need changes in shared code, except in the places listed under [What else a new agent touches](#what-else-a-new-agent-touches).

In the examples below, the agent name is `mycli`. The agent name is the `--agent` value; it is lower case and may contain hyphens, such as `copilot-cli`. Python module names use underscores instead (`copilot_cli.py`).

## The checklist

| Piece | File | Test that fails until it is there |
|---|---|---|
| Agent spec | `src/specular/adapters/agents/mycli.py` | `test_agent_template.py` checks the template; the registry tests below check your copy |
| Registry entry | `src/specular/adapters/agents/__init__.py` | none: an agent that is not registered is not tested. Once registered, the tests in the next rows fail until they list it. |
| Registry tests | `tests/unit/adapters/test_agents.py` | `test_every_agent_has_a_spec` (add the name to `AGENT_NAMES`), `test_skill_references` (add the agent's skill reference form) |
| Minimal stream | `tests/unit/adapters/test_agent_conformance.py` | `test_a_completed_turn_succeeds`, `test_a_rate_limit_exits_with_the_rate_limit_code`, `test_a_failure_does_not_complete_the_turn` (add the agent to `STREAMS`) |
| Matrix column | `docs/agents/README.md`, and `COLUMNS` in `tests/unit/adapters/test_agent_matrix.py` | `test_the_matrix_has_one_column_per_registered_agent`; once the column is there, `test_every_row_has_one_status_per_agent` and `test_a_mapped_trait_agrees_with_its_row` check its cells |
| Adapter | `src/specular/adapters/mycli.py` and `scripts/launch/adapters/mycli.sh` | none: write `tests/unit/adapters/test_mycli.py` |
| Agent page | `docs/agents/mycli.md` | none: review checks it |

Run the adapter tests with `uv run pytest tests/unit/adapters`, and the checks CI runs: `ruff check`, `ruff format --check`, `mypy` and, for the launch script, `shellcheck`.

## 1. The agent spec

Copy `src/specular/adapters/agents/_template.py` to `src/specular/adapters/agents/mycli.py`. The template writes out every field of `AgentSpec`, `AgentTraits`, `AgentStream` and `AgentUsage`; `src/specular/adapters/agents/spec.py` says what each field means. A field left at the template's value is the default: the agent does not have that behavior, and shared code treats it as it treats any agent without it. You may delete the fields you leave at their defaults once the spec is done, as the existing agent modules do.

Replace every `<...>` placeholder:

- `name`: the agent name, `mycli`.
- `model_env` and `effort_env`: the environment variables the adapter reads when no model or effort is given, such as `MYCLI_MODEL`. Use `None` for a setting the adapter does not read.
- `no_quota_reason`: the reason shown to users after a rate limit, because Specular cannot read this agent's quota. Set it to `None` only when the agent has a quota query (see the `quota_query` agent trait).

Then rewrite the stream hooks for the CLI's own JSON records. The template's hooks read a made-up stream, described in its docstring. Every agent needs four of them:

- `error_payload`: the provider error of a failed record. Shared code tests only this payload for a rate limit, a policy block or a transient failure, so text the agent writes elsewhere in the stream cannot trigger a retry.
- `session_id`: the native session id a record carries. Exact resume needs it.
- `parser`: the lines of the readable log (`agent.log` and the progress view) for one record.
- `tracker`: a `StreamTracker` subclass that finds the terminal record and says whether the turn completed.

Set `terminal_error` as well when the CLI's stream shows whether the turn completed: it gives the agent a [completion check](README.md#completion-check). The other `AgentStream` fields cover one agent's quirks; leave them at their defaults unless the CLI has the same quirk as the agent that uses them. The existing modules show each hook in use, for example `agy.py` (a short one) and `pi.py`.

Set an agent trait only when the adapter really provides the mechanism it names; [Agent traits](#agent-traits) lists what each one requires.

### Rules for the module

- **Standard library only.** An adapter run by path imports the registry as the top-level package `agents`, without the `specular` package (see `scripts/launch/adapters/claude-code.sh`). `test_registry_imports_only_the_standard_library` checks this. Write text helpers as `render.summary(...)`, never `from .render import summary`: `render.py` loads them on first use. A hook that needs other Specular code imports it inside the function, as the `compact` clients do.
- **No shared state.** A hook receives one record and returns a value; per-stream state lives in the tracker, which shared code creates once per stream.

### The registry entry

In `src/specular/adapters/agents/__init__.py`, import the module and add it to the tuple that builds `AGENTS`:

```python
from . import agy, claude_code, codex, copilot_cli, cursor_cli, mycli, opencode, pi
...
    {spec.name: spec for spec in (m.SPEC for m in (agy, claude_code, codex, copilot_cli, cursor_cli, mycli, opencode, pi))}
```

`AGENTS` is keyed by agent name only; `find_agent` also accepts the agent's alternate names.

## 2. The adapter

The pipeline runs `scripts/launch/adapters/<agent name>.sh` (`phaselib.py` and `pipelinelib.py` build this path from the `--agent` value), and stops with "Unknown agent" when the file does not exist. Shared code finds the agent spec by the launch script's file name, so the script must be named after the agent name exactly.

The launch script only starts the Python adapter:

```bash
#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/../../../src/specular/adapters/mycli.py" "$@"
```

The adapter, `src/specular/adapters/mycli.py`, accepts the options every adapter accepts (`--prompt`, `--prompt-file`, `--log`, `--model`, `--effort`, `--max-turns`, `--claude-alias`, `--resume-state`, `--system-prompt-file`, `--background`, `--help`), builds the CLI's command line and runs it. For a CLI that prints JSON lines, `src/specular/adapters/pi.py` is the shortest example. It uses three shared helpers:

- `utils.json_cli.parse_options` parses the options and reads the model and effort environment variables;
- `utils.resume.read_session_id` reads the native session to resume from `--resume-state`;
- `utils.json_cli.run_json_cli` runs the CLI with the prompt on standard input, reads its stream with the agent spec, writes the readable log, the activity log and the `.usage.json` file next to the log, records the native session in the resume state, and returns the exit status.

Pass the agent name to these helpers (`run_json_cli("mycli", ...)`), not an alternate name. The adapter's exit status follows the contract in `src/specular/adapters/utils/contract.py`: for example 75 for a rate limit, 76 for a policy block and 74 for a transient failure. `run_json_cli` produces these from the stream.

The adapter also runs by path, so it imports the shared helpers both ways, as `pi.py` does:

```python
if __package__:
    from .utils.json_cli import AdapterArgumentError, parse_options, run_json_cli
else:
    from utils.json_cli import AdapterArgumentError, parse_options, run_json_cli  # type: ignore[import-not-found, no-redef]
```

## 3. Tests

- In `tests/unit/adapters/test_agents.py`, add the agent name to `AGENT_NAMES`, its skill reference form to `test_skill_references`, and its row to `test_model_and_effort_settings`. The other tests there list which agents have each agent trait; add the agent to each trait it sets.
- In `tests/unit/adapters/test_agent_conformance.py`, add the agent to `STREAMS`: a stream that completes a turn in session `"s1"`, and a function that returns a failed record carrying a given error text. The conformance tests then run the agent's spec through the shared stream code, and check that its fields agree with its agent traits.
- Write `tests/unit/adapters/test_mycli.py` for the adapter: the command line it builds from each option, resume, and its exit status for a success, a rate limit and a failure. `tests/unit/adapters/harness.py` runs an adapter through its launch script with a fake CLI on `PATH` (used by `test_pi.py`); `test_agy.py` writes its own fake CLI instead. If you use the harness, add the agent's model and effort variables to its `_VOLATILE` list.

## 4. Docs

Both docs pieces are required, even though no test checks the page:

- **The agent page.** Copy [`_template.md`](_template.md) to `docs/agents/mycli.md` and follow the rules in its opening comment. The page describes how the adapter provides each capability and what happens when it does not; it never writes a support status.
- **The matrix column.** In [`README.md`](README.md), add the agent to the table of agents and to the [support tiers](README.md#support-tiers), and add a column to the [capability matrix](README.md#capability-matrix) with a status for every row, read from the code. Footnote every partial or pending cell, and every cell whose fallback differs from the capability's default fallback. Add the column heading to `COLUMNS` in `tests/unit/adapters/test_agent_matrix.py`.

The matrix is written by hand and checked by a test only for the agent traits that map to a row (`TRAIT_ROWS` in `test_agent_matrix.py`); see [ADR 0001](../adr/0001-agent-traits-and-checked-matrix.md). Review checks the other rows against the page.

## What else a new agent touches

Besides its own files, a new agent is named in these places. No test checks them.

- **`scripts/infra/setup.sh`**: `specular setup` installs skills and registers MCP servers with code for each agent. The loop at `setup.sh:513` installs skills for OpenCode, Pi and Antigravity CLI into each agent's own directory (the `case` at `setup.sh:516`); Claude Code, Codex, Copilot CLI and Cursor CLI have their own sections. A new agent that supports [setup-time skills and MCP](README.md#setup-time-skills-and-mcp) adds its install there. This is the accepted exception to "shared code does not name agents".
- **Lists of agents for users**: the `--agent` help in `src/specular/pipelinelib.py:182`, the usage message in `src/specular/adapters/utils/event_stream.py:535`, the agent list in `README.md:41`, and in `docs/Usage.md` the requirements table (line 26), the list of adapters (line 168), the table of agents and authentication (line 352 on) and the `--agent` option (line 492). If the agent supports the sandbox, also the sandbox section of `docs/Usage.md` (lines 41 and 58).
- **`CHANGELOG.md`**: an entry for the new agent.

## Agent traits

An agent trait is a fact about an agent that shared code branches on. Some traits name a mechanism that exists only in one agent's adapter, so setting one means the adapter must provide it:

| Agent trait | Set it when | What else it needs |
|---|---|---|
| `native_compaction` | the CLI can compact an existing session | `compact`, an async client in the module |
| `quota_query` | Specular can read the account's remaining quota | `quota` (an `AgentQuota`), and `no_quota_reason=None`; the existing checks live in `src/specular/quota.py` |
| `stop_hook` | the adapter installs Specular's Stop hook in the CLI | `stop_gate_subcommand`; `stop_gate.py` answers in the Claude Code and Codex hook format |
| `sandbox` | the adapter runs the CLI through `utils.sandbox.wrap` when `SPECULAR_SANDBOX=on` | nothing else |
| `last_message_file` | the adapter writes the final answer to `.last-message.txt` beside the log | |
| `config_profile` | the adapter accepts a Codex config profile (`codex_profile`) | |
| `task_complete_yield` | the agent ends a context-control invocation with its native `task_complete` tool | |
| `tlc_tool_json` | the agent's MCP config takes the TLC server from `SPECULAR_TLC_TOOL_JSON` | |
| `account_alias` | the adapter runs under a Claude Code account alias | |

`skill_ref` is not a trait but has the same limit: `"invocation"` adds the Specular Codex plugin's prefix (`src/specular/skill_refs.py`), so a new agent uses `"name"` or `"skill_file"`.

When shared code needs to branch on something no trait covers, add a trait instead of comparing the agent name:

1. Add the field to `AgentTraits` in `spec.py`, with a comment, defaulting to `False`, and set it in the agents that have it.
2. Add it to `_template.py`; `test_the_template_writes_out_every_field` fails until you do. The same holds for a new field of `AgentSpec`, `AgentStream` or `AgentUsage`.
3. Add a test in `test_agents.py` that lists which agents have it.
4. If the trait decides a matrix row, add it to `TRAIT_ROWS` in `test_agent_matrix.py`.

A trait is added by the change that first reads it.
