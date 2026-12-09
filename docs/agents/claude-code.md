# Claude Code

Claude Code (`--agent=claude-code`) is the default agent, and the only one that can switch between several accounts.

## Setup

Install [Claude Code](https://code.claude.com/docs/en/setup) and log in once by running `claude`. Installed globally, the skills go to `~/.claude/skills` and the MCP servers are registered for your user; installed for the Specular checkout, the skills go to `.claude/skills` in the checkout and the servers are registered for that project.

## Models and accounts

Claude Code also reads `CLAUDE_MODEL`. The effort is one of `low`, `medium`, `high`, `xhigh` or `max`. Pipeline runs use `max` when you give no effort; `--effort=default` leaves the choice to Claude Code.

To use another Claude account, log in to it once with its own configuration directory, install Specular's skills and MCP servers there, and select it by name with `--claude-alias=NAME` or `CLAUDE_ALIAS=NAME`:

```bash
CLAUDE_CONFIG_DIR=~/.work claude      # log in to the second account once
CLAUDE_ALIAS=work specular setup      # install skills and MCP servers for it
specular run mysys --claude-alias=work --artifact=/path/to/repo
```

The alias `NAME` selects the account in `~/.NAME`; the default, `claude`, selects `~/.claude`. The quota check uses the same account. A run remembers its account, so continuing it with `--run-id` under another alias is refused unless you add `--fresh-context`.

## Sandbox

Resuming a session in the sandbox needs Claude Code 2.1.234 or newer. With an older version, Specular prints a warning, and a retried or resumed turn fails.

## Resource monitoring

Specular reads the account's subscription usage with `curl`; without `curl` it prints a warning and runs without the check. Claude Code's five-hour window uses the `QUOTA_SHORT` threshold and its seven-day window the `QUOTA_LONG` threshold; see [Agents](README.md#resource-monitoring).
