#!/usr/bin/env python3
"""Register Specular MCP servers in Cursor CLI's user configuration.

Cursor CLI has no `mcp add` command; it reads servers from ~/.cursor/mcp.json
(and a workspace's .cursor/mcp.json). This helper adds one stdio server entry
without disturbing anything else in the file:

  * an identical existing entry is left alone ("already configured");
  * a different entry under the same name, an unreadable/invalid file, or a
    symbolic link is never rewritten (the user resolves it);
  * otherwise the entry is added and the file replaced atomically.

The per-run servers (TLC task tools and context tools) get constant entries
that take each run's values from the environment; see
src/specular/adapters/utils/cursor_mcp_launch.py.

Usage: setup_cursor_mcp.py CONFIG_FILE NAME PROJECT_ROOT PYTHON SERVER
       setup_cursor_mcp.py CONFIG_FILE --run-server NAME PROJECT_ROOT
Exit status: 0 configured or already configured, 3 left unchanged, 2 usage.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

UNCHANGED = 3
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/specular/adapters/utils"))
import cursor_mcp_launch  # noqa: E402


def entry(project_root: str, python: str, server: str) -> dict[str, object]:
    return {"command": python, "args": [server], "env": {"SPECULAR_ROOT": project_root}}


def register(config: Path, name: str, wanted: dict[str, object]) -> tuple[int, str]:
    if config.is_symlink():
        return UNCHANGED, f"{config} is a symbolic link; add the '{name}' server manually"
    payload: object = {}
    if config.exists():
        try:
            payload = json.loads(config.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            return UNCHANGED, f"{config} could not be read as JSON ({exc}); it was left unchanged"
    if not isinstance(payload, dict) or not isinstance(payload.get("mcpServers", {}), dict):
        return UNCHANGED, f"{config} does not hold an mcpServers object; it was left unchanged"
    servers = payload.setdefault("mcpServers", {})
    if name in servers:
        if servers[name] == wanted:
            return 0, f"Cursor MCP already configured: {name}"
        return UNCHANGED, f"Cursor MCP '{name}' in {config} differs from Specular's and was left unchanged"
    servers[name] = wanted
    config.parent.mkdir(parents=True, exist_ok=True)
    fd, raw = tempfile.mkstemp(prefix=f".{config.name}.", dir=config.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
        if config.exists():
            os.chmod(raw, config.stat().st_mode & 0o777)
        os.replace(raw, config)
    except BaseException:
        Path(raw).unlink(missing_ok=True)
        raise
    return 0, f"Cursor MCP configured: {name}"


def _register_and_report(config: str, name: str, wanted: dict[str, object]) -> int:
    status, message = register(Path(config), name, wanted)
    print(message)
    if status == UNCHANGED:
        # Like the other agents' setup, show what to add by hand.
        print(f'  Add under "mcpServers" in {config}: {json.dumps({name: wanted})[1:-1]}')
    return status


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "--run-server" and argv[2] in cursor_mcp_launch.SERVERS:
        config, _, name, project_root = argv
        # The adapter compares against entries built from its own resolved location.
        return _register_and_report(config, name, cursor_mcp_launch.entry(name, Path(project_root).resolve()))
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    config, name, project_root, python, server = argv
    return _register_and_report(config, name, entry(project_root, python, server))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
