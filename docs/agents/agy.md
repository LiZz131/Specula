# Antigravity CLI

Antigravity CLI (`--agent=agy`) does not report cost.

## Setup

Install [Antigravity CLI](https://antigravity.google/docs/getting-started/) so that `agy` is on your `PATH`, then log in once in an interactive `agy` session.

Global setup uses `~/.gemini/config/skills`, which the Antigravity app also reads.
Local setup uses `.agents/skills` in the [selected project](README.md).
Both options use `agy mcp add` to register servers in `~/.gemini/config/mcp_config.json`.
Setup increases the tool timeout from 3 to 30 minutes.

## Models and accounts

Antigravity CLI also reads `AGY_MODEL` and `AGY_EFFORT`; `agy models` lists the model names.

## Resource monitoring

Antigravity CLI reports no cost, so the summary leaves the cost of its work empty. Specular reads the quota with `agy -p /usage`, for the model the run uses.
