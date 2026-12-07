<!--
Agent page template. Copy this file to docs/agents/<agent name>.md, fill it in, and
add the agent to the table in README.md.

- README.md describes what is the same for every agent. Write here only what is
  different for this agent or missing from README.md. When a section has nothing
  specific, keep the heading and write "Nothing specific to <agent>; see
  [Agents](README.md#<section>)."
- Write only what changes what a user does or sees; leave out how Specular drives
  the agent internally. Describe how the agent works today, not its bugs: a bug goes
  into an issue and gets fixed.
- Write paragraphs in plain English, with no symbols or emoji. Give an example only
  where the agent's syntax is unusual. Drop "Other notes" when there is nothing to say.
Delete this comment.
-->

# <Agent display name>

<Agent display name> (`--agent=<agent name>`) <one sentence on what a user should know before choosing it>.

## Setup

<How to install the CLI and log in. Where `specular setup` puts the skills and MCP servers for this agent, and anything it does not do.>

## Models and accounts

<The agent's own model and effort variables, and anything unusual about model names or effort values. How the agent picks its account, if that differs.>

## Sandbox

<Anything about the sandbox that differs for this agent.>

## Resource monitoring

<What differs in the tokens, cost or quota check for this agent.>

## Other notes

<Anything specific to this agent that a user needs and that fits none of the sections above.>
