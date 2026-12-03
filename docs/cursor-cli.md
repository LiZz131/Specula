# Cursor CLI

Select Cursor CLI with `--agent=cursor-cli`, or with `"agent": "cursor-cli"` in a profile of a [hybrid agent configuration](Usage.md#hybrid-agent-configuration). Specular runs the Cursor CLI executable `cursor-agent`. It has been tested with Cursor CLI 2026.11.22-e9042b2 on Linux with the `grok-4.7-low` model; older builds still run but print a warning.

## Install and authenticate

Install the CLI with `curl https://cursor.com/install -fsS | bash`, then authenticate once with `cursor-agent login`, or set `CURSOR_API_KEY`. `specular setup` then installs Specular's skills and MCP servers for Cursor; see [Skills and MCP servers](#skills-and-mcp-servers).

## Models and reasoning effort

Cursor CLI has no reasoning-effort option. The effort is part of the model name, so choose a model name that includes it. `cursor-agent models` lists the names, for example `grok-4.7-low` and `grok-4.7-high`. Names do not follow one pattern: some put the effort at the end, some in the middle (`claude-opus-5-thinking-high`), and some have no effort levels.

Set the model with `--model`, with `CURSOR_MODEL`, or with a profile's `model`:

```json
"profiles": {
  "cursor": {"agent": "cursor-cli", "model": "grok-4.7-low"}
}
```

`--effort`, `CURSOR_EFFORT`, and a profile's `effort` are accepted, but Cursor does not use them: each agent launch prints a warning that the effort is ignored. `run.json` still records the requested effort. Avoid the `-fast` model variants unless you want Cursor's faster, higher-priced models.

## How Specular runs Cursor

Specular runs `cursor-agent -p --output-format stream-json --stream-partial-output --trust --force` in the step's working directory, so the agent edits files and runs shell commands without prompting. Without `--force`, Cursor rejects shell commands silently. The prompt is passed on standard input, so its size is not limited by the command line.

Cursor has no system-prompt option and reads rule files only from the workspace, so Specular places its rules at the start of the prompt instead of writing files into your repository. Skills are referenced by their file paths under the Specular checkout.

Each run's readable log, raw event stream (`.activity.jsonl`), and token usage (`.usage.json`) are recorded. Cursor reports no cost, so the resource summary marks Cursor cost as incomplete.

Specular resumes the exact Cursor chat recorded for a turn with `--resume`. Cursor does not reject an unknown chat ID: it silently starts an empty chat under that ID. Before resuming, Specular therefore checks that Cursor still stores the chat (under `$CURSOR_CONFIG_DIR/chats` or `~/.cursor/chats`), and refuses to resume one that has been removed. Cursor keeps chats and other per-directory state under `~/.cursor` for every working directory it runs in, including the temporary directories used for bug confirmation; Specular does not remove them.

## Skills and MCP servers

`specular setup` installs the skills into `~/.cursor/skills` and registers Specular's three MCP servers in `~/.cursor/mcp.json`. It never overwrites an existing entry with the same name; it prints the entry to add by hand instead. Pipeline runs do not depend on the installed skills, but interactive use does. The Cursor editor reads the same `~/.cursor/mcp.json`, so the servers also appear there.

Cursor also loads skills from `~/.claude/skills`, `~/.codex/skills`, and `~/.agents/skills`. A skill in `~/.cursor/skills` takes precedence over one with the same name there, so rerun `specular setup` after moving or updating the checkout to keep the agent from reading another checkout's copy.

The TLC task tools (`specular_tlc`), and in single-session and incremental runs the context tools (`specular_context`), exist only for one run. Specular writes them into a temporary Cursor plugin and passes it with `--plugin-dir` on every Cursor launch, including resumed chats, then deletes it when the launch ends. The plugin is created in the run's `.tlc-tasks` directory, so one left behind by a launch that Specular had to kill stays inside the run. Cursor loads these servers without approval and does not add them to `~/.cursor/mcp.json` or the working directory, so they never appear outside Specular runs, and runs in the same directory do not affect each other. They appear to the agent as `plugin-specular-specular_tlc` and `plugin-specular-specular_context`. Cursor CLI builds without `--plugin-dir` reject the option and the launch fails; update the CLI to the tested version or later.

Cursor ends every MCP tool call after 60 seconds. Each TLC wait therefore returns before that limit and the agent waits again. Other MCP calls that run longer than 60 seconds fail, and the agent falls back to the equivalent shell scripts.

## Account and team rules

Cursor applies the User Rules of your Cursor account (Cursor Settings → Rules) and any Team Rules set by your team's administrators to every Specular run, including headless ones. They are stored with the account rather than on this machine, so they apply on every machine where you are logged in, and Specular cannot turn them off. A rule meant for interactive use can change Specular's results: for example, a rule asking for replies in another language makes agents write confirmation reports in that language. Review these rules before starting a run and remove ones that conflict with Specular's workflow.

## Usage check

Specular checks your Cursor plan usage only when `SPECULAR_CURSOR_QUOTA=1` is set, because the check reads an endpoint Cursor does not document (the one behind the CLI's `/usage`), with the login stored by `cursor-agent login`. With it set, when the plan usage for a run's model is above the threshold (95% by default; `QUOTA_LONG`, or `--threshold-long` for `specular batch`), Specular waits for the billing cycle to reset if that is at most seven days away. Otherwise the run stops, and `specular batch` skips the task and continues with the queue. If the usage cannot be read, for example when `CURSOR_API_KEY` is set, the run proceeds without the check.

## Single-session and incremental runs

With `--orchestration=single-session` and `--incremental`, Cursor CLI has no command that compacts a conversation from a script. When the controller requests compaction, Specular continues the same chat without compacting it, as with Antigravity CLI; Cursor summarizes the conversation itself when the context window fills. Policy recovery likewise skips its compaction step for Cursor CLI: after the same-session continuations it starts a fresh conversation.

## Sandbox

With `SPECULAR_SANDBOX=on`, Cursor runs in the same sandbox as Claude Code and Codex (see [Optional sandbox dependencies](Usage.md#optional-sandbox-dependencies)). Cursor exits unless it can write its own state, so the sandbox also allows writes to this workspace's entries in Cursor's state directories, following the names Cursor CLI uses:

- `chats/<MD5 of the directory>` in Cursor's configuration directory (`~/.cursor`, or `CURSOR_CONFIG_DIR`);
- in `projects` under Cursor's data directory (`~/.cursor`, or `CURSOR_DATA_DIR`): the entries named after the directory, after its Git root, and after each directory Specular adds with `--add-dir` (Cursor trusts each one), and the directory of the workspace's worker socket.

On every launch, even with `--sandbox disabled`, Cursor checks that its own sandbox can run on this host: it writes a temporary policy file to `CURSOR_SANDBOX_POLICY_DIR` (`~/.cursor/sandbox-policies` by default), runs its sandbox helper with it, and deletes it. The adapter points `CURSOR_SANDBOX_POLICY_DIR` to a directory private to the launch, removed afterwards, so `~/.cursor/sandbox-policies`, which also holds the walk cache of Cursor's own sandbox, stays read-only. Everything else, including `mcp.json`, skills, rules, hooks, plugins, and other workspaces' chats and project data, stays read-only. If a Cursor CLI release names these entries differently, Cursor fails to start in the sandbox (for example `EROFS` or `Failed to trust workspace`); the adapter follows Cursor CLI 2026.12.01.

## Limitations
- Cursor does not provide Specular's agent-side stop gate.
- `--max-turns` is accepted but not enforced.
