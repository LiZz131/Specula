#!/usr/bin/env bash
# EXPERIMENT ONLY: which codex test leaves specular-codex-session-* behind?
set -u
uname -s
echo "== 1. ported test alone, fresh TMPDIR"
export TMPDIR="$(mktemp -d)"
uv run pytest tests/unit/adapters/test_codex.py -k usage_write_failure -p no:xdist -q 2>&1 | tail -3
ls -A "$TMPDIR" | grep -E 'codex-session' || echo "(no session file left)"
echo "== 2. every codex test one by one, fresh TMPDIR; report each that leaves a session file"
export TMPDIR="$(mktemp -d)"
uv run pytest tests/unit/adapters/test_codex.py --collect-only -q -p no:xdist 2>/dev/null | grep '::' > ids.txt
wc -l < ids.txt
while IFS= read -r id; do
  before="$(ls -A "$TMPDIR" | grep -c codex-session)"
  out="$(uv run pytest "$id" -p no:xdist -q 2>&1 | tail -1)"
  after="$(ls -A "$TMPDIR" | grep -c codex-session)"
  if [[ "$after" != "$before" ]]; then echo "LEAK $before->$after: $id :: $out"; fi
  case "$out" in *failed*) echo "FAILED: $id :: $out";; esac
done < ids.txt
ls -A "$TMPDIR" | grep codex-session || true
