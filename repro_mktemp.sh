#!/bin/bash
# Repro: a mktemp template with a suffix after the Xs (codex.sh:489).
set -u
dir="$(mktemp -d)"
echo "uname: $(uname -sr)"
for i in 1 2; do
  if f="$(mktemp "$dir/specular-codex-session-XXXXXX.id")"; then echo "call $i: created $f"; else echo "call $i: mktemp failed (exit $?)"; fi
done
ls "$dir"
rm -rf "$dir"
