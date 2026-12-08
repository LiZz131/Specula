# Antigravity CLI

Antigravity CLI (`--agent=agy`) does not report cost.

## Setup

Install [Antigravity CLI](https://antigravity.google/docs/getting-started/) so that `agy` is on your `PATH`, then log in once in an interactive `agy` session. The skills go to `.agents/skills` in the Specular checkout, and the MCP servers are registered with `agy mcp add`.

## Models and accounts

Antigravity CLI also reads `AGY_MODEL` and `AGY_EFFORT`; `agy models` lists the model names.

## Sandbox

Antigravity CLI saves its conversations, transcripts, caches and logs in `~/.gemini/antigravity-cli`, so the sandbox lets it write there. The rest of `~/.gemini`, including its settings, skills, hooks and MCP configuration, stays read-only. On macOS, Antigravity CLI may also open pseudo-terminals, which it uses to run shell commands.

## Resource monitoring

Antigravity CLI reports no cost, so the summary leaves the cost of its work empty. Specular reads the quota with `agy -p /usage`, for the model the run uses.
