# Antigravity CLI

Antigravity CLI (`--agent=agy`) does not report cost.

## Setup

Install [Antigravity CLI](https://antigravity.google/docs/getting-started/) so that `agy` is on your `PATH`, then log in once in an interactive `agy` session.

Installed globally, the skills go to `~/.gemini/config/skills`, which the Antigravity app reads too; installed for the Specular checkout, they go to `.agents/skills` in the checkout, where `agy` finds them only when it starts inside the checkout. The MCP servers are registered with `agy mcp add` in `~/.gemini/config/mcp_config.json`, each with a 30-minute timeout, because Antigravity CLI otherwise stops a tool call after 3 minutes.

## Models and accounts

Antigravity CLI also reads `AGY_MODEL` and `AGY_EFFORT`; `agy models` lists the model names.

## Resource monitoring

Antigravity CLI reports no cost, so the summary leaves the cost of its work empty. Specular reads the quota with `agy -p /usage`, for the model the run uses.
