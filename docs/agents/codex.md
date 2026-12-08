# Codex

Codex (`--agent=codex`) can also run models from other providers through Codex config profiles; see [Models and accounts](#models-and-accounts).

## Setup

Install the [Codex CLI](https://github.com/openai/codex) and log in with it. Specular uses the login and configuration in `CODEX_HOME` (`~/.codex` by default).

For Codex, `specular setup` offers two ways to install. Answering `y` installs the skills, globally into `~/.agents/skills` or into `.agents/skills` in the Specular checkout, and registers the MCP servers with `codex mcp add`. Answering `plugin` installs everything as one Codex plugin, `specular-codex@specular`, which is easier to update and remove. Codex installs plugins for its whole configuration rather than for one project, so setup asks before making that change. To update the plugin, rerun `specular setup` and choose `plugin` again.

## Models and accounts

Codex also reads `CODEX_MODEL` and `CODEX_EFFORT`. Without them it uses the values in its `config.toml`.

An agent profile's `codex_profile` selects a Codex config profile, a file `$CODEX_HOME/NAME.config.toml` that Codex layers over `config.toml`. It is a settings layer, not an account, and is mainly used to run an agent profile on another provider's model, as described in [Use other model providers with Codex](../codex-model-providers.md). The file must exist; otherwise the launch stops instead of quietly falling back to the base configuration.

## Sandbox

Nothing specific to Codex; see [Agents](README.md#sandbox).

## Resource monitoring

Specular reads Codex's token usage and cost after each launch with `ccusage`, which it runs through `npx`. This needs Node.js and, the first time, network access to download `ccusage`; without them the run continues and the summary marks the usage as incomplete.

Specular cannot read the Codex quota, so it waits one hour after a rate limit.
