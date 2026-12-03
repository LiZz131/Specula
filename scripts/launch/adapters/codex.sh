#!/usr/bin/env bash
# Adapter: codex
#
# Thin shim → Python port (src/specular/adapters/codex.py). Forwards args
# verbatim; the exit code propagates via exec. Behavior pinned by
# tests/unit/adapters/test_codex.py. Original bash impl is in git history.
# Invoked by file path, not `python3 -m`: see claude-code.sh for why.
set -euo pipefail
SCRIPT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/../../../src/specular/adapters/codex.py" "$@"
