"""Start one of a run's Specular MCP servers under Cursor CLI.

Cursor CLI has no option that adds an MCP server for one run, so ``specular
setup`` registers the per-run servers once in ``~/.cursor/mcp.json`` with the
constant entries from :func:`entry`. Cursor starts MCP servers with a minimal
environment (HOME, PATH, USER, ...), not the agent's, but it expands
``${env:NAME}`` in an entry from the agent's environment. So the Cursor adapter
exports each server's launch description for the run, base64-encoded JSON
``{"server": PATH, "env": {NAME: VALUE}}``, and the entry passes it to this
launcher in ``SPECULAR_CURSOR_MCP``. The launcher, run by the server's own
Python, applies that environment and replaces itself with the server.

Outside a Specular run the variable is unset and Cursor passes the
``${env:...}`` text unchanged; the launcher then serves no tools, so the
user's own Cursor sessions list the server as ready and empty instead of
failed. Apart from that case this module uses only the standard library, so
the setup helper can import it.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import sys
from pathlib import Path

VARIABLE = "SPECULAR_CURSOR_MCP"
# Server name -> (its tool Python under the Specular root, the variable holding its launch description)
SERVERS = {
    "specular_tlc": ("tools/tlc_tools/.venv/bin/python", "SPECULAR_CURSOR_MCP_TLC"),
    "specular_context": ("tools/context_control/.venv/bin/python", "SPECULAR_CURSOR_MCP_CONTEXT"),
}
_LAUNCHER = "src/specular/adapters/utils/cursor_mcp_launch.py"


def entry(name: str, root: Path) -> dict[str, object]:
    """The ``~/.cursor/mcp.json`` entry for ``name`` in the Specular checkout at ``root``."""
    python, variable = SERVERS[name]
    return {
        "command": str(root / python),
        "args": ["-I", str(root / _LAUNCHER), name],
        "env": {VARIABLE: f"${{env:{variable}}}"},
    }


def decode(raw: str) -> tuple[str, dict[str, str]]:
    """Return the server path and environment of a launch description."""
    try:
        spec = json.loads(base64.b64decode(raw.encode("ascii"), validate=True))
    except (UnicodeError, binascii.Error, ValueError) as exc:
        raise ValueError(f"{VARIABLE} is not a base64-encoded JSON launch description") from exc
    server = spec.get("server") if isinstance(spec, dict) else None
    env = spec.get("env") if isinstance(spec, dict) else None
    if not isinstance(server, str) or not server:
        raise ValueError(f"{VARIABLE} names no server")
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise ValueError(f"{VARIABLE} has an invalid environment")
    return server, env


def _serve_no_tools(name: str) -> int:
    from mcp.server.fastmcp import FastMCP  # the tool environment's own dependency

    FastMCP(name).run()
    return 0


def main(argv: list[str]) -> int:
    name = argv[0] if argv else "specular"
    raw = os.environ.pop(VARIABLE, "")
    if not raw or raw.startswith("${env:"):
        return _serve_no_tools(name)
    try:
        server, extra = decode(raw)
    except ValueError as exc:
        print(f"specular cursor MCP launcher: {exc}", file=sys.stderr)
        return 2
    os.execve(sys.executable, [sys.executable, server], {**os.environ, **extra})
    return 1  # not reached


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
