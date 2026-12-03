# Adding an agent

This page is for contributors who add support for a new agent CLI. A new agent needs:

1. **An agent spec**: one module in `src/specular/adapters/agents/`, copied from `_template.py`, and one entry in the agent registry.
2. **An adapter**: the program that runs the CLI, and its launch script.
3. **Tests**: the agent's entries in the registry tests, and the adapter's own tests.
4. **Docs**: one agent page from the [agent page template](_template.md), and one column in the [capability matrix](README.md#capability-matrix).

Shared code (the pipeline, the stream reader, usage and quota code) reads everything it needs to know about an agent from its agent spec. It does not compare agent names, and a unit test checks that it does not (`test_only_the_agent_modules_compare_agent_names` in `tests/unit/adapters/test_agents.py`). So a new agent should not need changes in shared code, except in the places listed under [What else a new agent touches](#what-else-a-new-agent-touches).

In the examples below, the agent name is `mycli`. The agent name is the `--agent` value; it is lower case and may contain hyphens, such as `copilot-cli`. Python module names use underscores instead (`copilot_cli.py`).

## The checklist

| Piece | File | Test that checks it |
|---|---|---|
| Agent spec | `src/specular/adapters/agents/mycli.py` | the tests in the rows below, once it is registered |
| Registry entry | `src/specular/adapters/agents/__init__.py` | none: an agent that is not registered is not tested. Once registered, the tests in the next rows fail until they list it. |
| Registry tests | `tests/unit/adapters/test_agents.py` | `test_every_agent_has_a_spec` (add the name to `AGENT_NAMES`), `test_skill_references` (add the agent's skill reference form) |
| Minimal stream | `tests/unit/adapters/test_agent_conformance.py` | `test_a_completed_turn_succeeds`, `test_a_rate_limit_exits_with_the_rate_limit_code`, `test_a_failure_does_not_complete_the_turn` (add the agent to `STREAMS`) |
| Matrix column | `docs/agents/README.md`, and `COLUMNS` in `tests/unit/adapters/test_agent_matrix.py` | `test_the_matrix_has_one_column_per_registered_agent`; once the column is there, `test_every_row_has_one_status_per_agent` and `test_a_mapped_trait_agrees_with_its_row` check its cells |
| Adapter | `src/specular/adapters/mycli.py` and `scripts/launch/adapters/mycli.sh` | none: write `tests/unit/adapters/test_mycli.py` |
| Agent page | `docs/agents/mycli.md` | none: review checks it |

Run `uv run pytest tests/unit/adapters` and the checks CI runs: `ruff check`, `ruff format --check`, `mypy` and, for the launch script, `shellcheck`.

## 1. The agent spec

Copy `src/specular/adapters/agents/_template.py` to `src/specular/adapters/agents/mycli.py`. The template writes out every field of `AgentSpec`, `AgentTraits`, `AgentStream` and `AgentUsage`; `src/specular/adapters/agents/spec.py` says what each field means. Apart from the `<...>` placeholders and the four stream hooks below, every value in the template is the field's default: the agent does not have that behavior, and shared code treats it as it treats any agent without it. You may delete the fields you leave at their defaults once the spec is done, as the existing agent modules do.

Replace the three placeholders in `SPEC`:

- `name`: the agent name, `mycli`.
- `model_env` and `effort_env`: the environment variables the adapter reads when no model or effort is given, such as `MYCLI_MODEL`. Use `None` for a setting the adapter does not read; `parse_options` (see [The adapter](#2-the-adapter)) needs both names, so an adapter without an effort variable parses its options itself, as `copilot_cli.py` does.
- `no_quota_reason`: the reason shown to users after a rate limit, because Specular cannot read this agent's quota. Set it to `None` only when the agent has a quota query (see the `quota_query` agent trait).

Then rewrite the stream hooks for the CLI's own JSON records, and replace the made-up records in the module's docstring with a few of the CLI's own. Every agent needs four hooks:

- `error_payload`: the provider error of a failed record. Shared code tests only this payload for a rate limit, a policy block or a transient failure, so text the agent writes elsewhere in the stream cannot trigger a retry.
- `session_id`: the native session id a record carries. Exact resume needs it.
- `parser`: the lines of the readable log (`agent.log` and the progress view) for one record.
- `tracker`: a `StreamTracker` subclass that finds the terminal record and says whether the turn completed.

Set `terminal_error` as well when the CLI's stream shows whether the turn completed: it gives the agent a [completion check](README.md#completion-check). The other `AgentStream` fields each cover behavior that only one existing agent has; leave them at their defaults unless the new CLI behaves the same way. The existing modules show each hook in use, for example `agy.py` (a short one) and `pi.py`.

Set an agent trait only when it holds for the agent; [Agent traits](#agent-traits) lists what each one requires.

### Rules for the module

- **Standard library only.** An adapter run by path imports the registry as the top-level package `agents`, without the `specular` package (see `scripts/launch/adapters/claude-code.sh`). `test_registry_imports_only_the_standard_library` checks this. Read the four text helpers `summary`, `readable`, `readable_fragment` and `tool_summary` as `render.<name>(...)`, never with `from .render import ...`: `render.py` loads them on first use. The event helpers in `render.py`, such as `text_event`, can be imported. A hook that needs other Specular code imports it inside the function, as the `compact` clients do.
- **No shared state.** A hook receives one record and returns a value; per-stream state lives in the tracker, which shared code creates once per stream.

### The registry entry

In `src/specular/adapters/agents/__init__.py`, import the module and add it to the tuple that builds `AGENTS`:

```python
from . import agy, claude_code, codex, copilot_cli, cursor_cli, mycli, opencode, pi
...
AGENTS: Mapping[str, AgentSpec] = MappingProxyType(
    {
        spec.name: spec
        for spec in (m.SPEC for m in (agy, claude_code, codex, copilot_cli, cursor_cli, mycli, opencode, pi))
    }
)
```

Run `ruff format` on the file: the longer line no longer fits in 120 characters.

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

The adapter, `src/specular/adapters/mycli.py`, accepts the options every adapter accepts (`--prompt`, `--prompt-file`, `--log`, `--model`, `--effort`, `--max-turns`, `--claude-alias`, `--resume-state`, `--system-prompt-file`, `--background`, `--help`), builds the CLI's command line and runs it. For a CLI that prints JSON lines, `src/specular/adapters/pi.py` is the shortest example. It answers `--help` itself, with its module docstring, and uses three shared helpers for the rest:

- `utils.json_cli.parse_options` parses the other options and reads the model and effort environment variables;
- `utils.resume.read_session_id` reads the native session to resume from `--resume-state`;
- `utils.json_cli.run_json_cli` runs the CLI with the prompt on standard input, reads its stream with the agent spec, writes the readable log, the activity log (`SPECULAR_ACTIVITY_LOG`) and the `.usage.json` file next to the log, records the native session in the resume state, and returns the exit status.

Pass the agent name to these helpers (`run_json_cli("mycli", ...)`), not an alternate name. The adapter's exit status follows the contract in `src/specular/adapters/utils/contract.py`: for example 75 for a rate limit, 76 for a policy block and 74 for a transient failure. `run_json_cli` produces these from the stream.

The adapter also runs by path, so it imports the shared helpers both ways, as `pi.py` does:

```python
if __package__:
    from .utils.json_cli import AdapterArgumentError, parse_options, run_json_cli
    from .utils.resume import ResumeStateError, read_session_id
else:
    from utils.json_cli import (  # type: ignore[import-not-found, no-redef]
        AdapterArgumentError,
        parse_options,
        run_json_cli,
    )
    from utils.resume import ResumeStateError, read_session_id  # type: ignore[import-not-found, no-redef]
```

## 3. Tests

- In `tests/unit/adapters/test_agents.py`, add the agent name to `AGENT_NAMES`, and its skill reference form to `test_skill_references`. Add its row to `test_model_and_effort_settings` too; that test checks only the agents it lists. The other tests there list which agents have each agent trait (`test_sandbox`, `test_stop_hook`, ...) and which set each usage field (`test_usage_scope`, `test_usage_hooks`); add the agent to each test of a trait or usage field it sets. Do not name the agent `gemini`: `test_unknown_name_has_no_spec` uses that name as an unknown one.
- In `tests/unit/adapters/test_agent_conformance.py`, add the agent to `STREAMS`: a stream that completes a turn in session `"s1"`, and a function that returns a failed record carrying a given error text. The conformance tests then run the agent's spec through the shared stream code, and check that its fields agree with its agent traits.
- Write `tests/unit/adapters/test_mycli.py` for the adapter: the command line it builds from each option, resume, and its exit status for a success, a rate limit and a failure. `tests/unit/adapters/harness.py` runs an adapter through its launch script with a fake CLI on `PATH` (used by `test_pi.py`, `test_opencode.py` and others); `test_agy.py` writes its own fake CLI instead. If you use the harness, add a constant for the launch script beside `PI_SH`, add the agent's model and effort variables to `_VOLATILE`, and to the fake CLI's model and effort variables in `_write_fake` if a test checks what the CLI sees.

## 4. Docs

Both are required, even though no test checks the agent page:

- **The agent page.** Copy [`_template.md`](_template.md) to `docs/agents/mycli.md` and follow the rules in its opening comment. The page describes how the adapter provides each capability and what happens when it does not; it never writes a support status.
- **The matrix column.** In [`README.md`](README.md), add the agent to the table of agents and to the [support tiers](README.md#support-tiers), and add a column to the [capability matrix](README.md#capability-matrix) with a support status for every row, read from the code. Mark a gap unsupported only when a code comment, the adapter's help or the repo's docs say the agent itself lacks the ability; mark every other gap pending. Footnote every partial or pending cell, and every cell whose fallback differs from the capability's default fallback. Add the column heading to `COLUMNS` in `tests/unit/adapters/test_agent_matrix.py`.

The matrix is written by hand and checked by a test only for the agent traits that map to a row (`TRAIT_ROWS` in `test_agent_matrix.py`); see [ADR 0001](../adr/0001-agent-traits-and-checked-matrix.md). Review checks the other rows against the page.

## What else a new agent touches

Besides its own files, a new agent is named in these places. No test checks them.

- **`scripts/infra/setup.sh`**: `specular setup` installs skills and registers MCP servers with code for each agent. The loop `for agent in opencode pi agy` installs skills for OpenCode, Pi and Antigravity CLI into each agent's own directory (the `case` at `setup.sh:516`); Claude Code, Codex, Copilot CLI and Cursor CLI have their own sections. A new agent that supports [setup-time skills and MCP](README.md#setup-time-skills-and-mcp) adds its install there, and a row to the `specular setup` table in `docs/Usage.md`. This is the accepted exception to the rule that shared code does not compare agent names.
- **Lists of agents for users**: the `--agent` help in `src/specular/pipelinelib.py`, the usage message of `main` in `src/specular/adapters/utils/event_stream.py`, the list of supported agents in `README.md`, and in `docs/Usage.md` the requirements table, the list of supported adapters, the table of agents and their authentication, and the `--agent` option. If the agent supports the sandbox, also the sandbox section of `docs/Usage.md`.
- **`CHANGELOG.md`**: an entry for the new agent.

## Agent traits

An agent trait is a fact about an agent that shared code branches on. Some agent traits require the adapter, or the agent spec, to provide something more:

| Agent trait | Set it when | What else it needs |
|---|---|---|
| `native_compaction` | the CLI can compact an existing session | `compact`, an async client in the module; without `usage.compaction`, an invocation that includes a compaction publishes incomplete usage |
| `quota_query` | Specular can read the account's remaining quota | `quota` (an `AgentQuota`), and `no_quota_reason=None`; the existing checks live in `src/specular/quota.py` |
| `stop_hook` | the adapter installs Specular's Stop hook in the CLI | `stop_gate_subcommand`; the adapter also runs `stop_gate.py reset` as `claude_code.py` and `codex.py` do. `stop_gate.py` answers in the Claude Code and Codex hook format, and its usage message names only `claude|codex` |
| `sandbox` | the adapter runs the CLI through `utils.sandbox.wrap` when `SPECULAR_SANDBOX=on` | the agent's own state directories passed as `write=`, as `agy.py` does |
| `last_message_file` | the adapter writes the final answer to `.last-message.txt` beside the log | |
| `config_profile` | the adapter accepts a Codex config profile (`codex_profile`) | |
| `task_complete_yield` | the agent ends a context-control invocation with its native `task_complete` tool | |
| `tlc_tool_json` | the agent's MCP config takes the TLC server from `SPECULAR_TLC_TOOL_JSON` | |
| `account_alias` | the adapter runs under a Claude Code account alias | |

`skill_ref` is not an agent trait, but one value is reserved: `"invocation"` adds the Specular Codex plugin's prefix (`src/specular/skill_refs.py`), so a new agent uses `"name"` or `"skill_file"`.

When shared code needs to branch on something no trait covers, add a trait instead of comparing the agent name:

1. Add the field to `AgentTraits` in `spec.py`, with a comment, defaulting to `False`, and set it in the agents that have it.
2. Add it to `_template.py`; `test_the_template_writes_out_every_field` fails until you do. The same holds for a new field of `AgentSpec`, `AgentStream` or `AgentUsage`.
3. Add a test in `test_agents.py` that lists which agents have it.
4. If the trait decides a matrix row, add it to `TRAIT_ROWS` in `test_agent_matrix.py`.

A trait is added by the change that first reads it.
