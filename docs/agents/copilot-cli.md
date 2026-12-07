# GitHub Copilot CLI

GitHub Copilot CLI (`--agent=copilot-cli`) needs Copilot CLI 1.0.51 or newer. It accepts prompts only up to a size limit, so debate prompts need another agent; see [Other notes](#other-notes).

## Setup

Install the CLI with `npm install -g @github/copilot` (Node.js 22 or newer), or on macOS and Linux with `curl -fsSL https://gh.io/copilot-install | bash`; GitHub's [installation guide](https://docs.github.com/en/copilot/how-tos/set-up/install-copilot-cli) lists other ways. Run `copilot` once and log in with its `/login` command. On machines without an interactive login, set `COPILOT_GITHUB_TOKEN`, `GH_TOKEN` or `GITHUB_TOKEN` to a fine-grained personal access token with the "Copilot Requests" permission. `COPILOT_HOME` selects Copilot's configuration directory as usual (`~/.copilot` by default).

Installed globally, the skills go to `~/.agents/skills`; installed for the checkout, they go to `.github/skills`, where Copilot finds them only when it starts inside the checkout. The MCP servers are always registered for your user, in `COPILOT_HOME`.

## Models and accounts

Copilot also reads `COPILOT_MODEL`. Without a model or effort, it uses the defaults in its own settings.

## Sandbox

Copilot exits unless it can record its session, so the sandbox lets it write that one session in `~/.copilot/session-state` (or `COPILOT_HOME`) and its session database, `session-store.db`, which holds the token usage. Other sessions, settings, MCP configuration, skills, hooks and plugins stay read-only.

## Resource monitoring

The cost is converted from the AI Credits Copilot records, at $0.01 per credit. It is the value of the usage: your bill may be lower when included or pooled credits cover it.

Specular checks the Copilot quota only when `SPECULAR_COPILOT_QUOTA=1` is set, because the check talks to Copilot through an interface GitHub may still change. With it set, Specular reads the account's limited quotas, such as monthly premium requests; quotas that allow paid overage are not checked. Without it, or when the quota cannot be read, Specular waits one hour after a rate limit.

## Other notes

Copilot CLI takes the prompt only as a command-line argument, which Linux limits to 128 KiB, so Specular stops a prompt over about 124,000 bytes before launching and says so in the phase log. Ordinary phase prompts fit; debate prompts with `--confirm-debate`, which include an earlier transcript, often do not. If you use debate, run the `confirm` phase with Claude Code or Codex through a [hybrid agent configuration](../Usage.md#hybrid-agent-configuration).
