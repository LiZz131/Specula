#!/usr/bin/env bash
# Prepare offline build deps for one source tree on the host (network allowed), then verify an offline test build.
# Usage: prep-deps.sh SYSTEM TREE
set -uo pipefail
sys=$1; tree=$2; rev=$(basename "$tree")
export BENCH_CACHE=$(readlink -f ~/ci-v2/cache/$sys) BENCH_SLOT=prep-${rev:0:8} BENCH_TREE=$tree BENCH_SYSTEM_DIR=~/ci-v2/bench/systems/$sys
source ~/ci-v2/bench/systems/$sys/env.sh
cd "$tree"
case $sys in
  zookeeper)
    mvn -B -o -q -pl zookeeper-server -am test-compile -DskipTests -Dcheckstyle.skip -Dspotbugs.skip -Drat.skip -Dmaven.repo.local=$BENCH_CACHE/m2 \
      || { echo "offline failed; filling online"; mvn -B -q -pl zookeeper-server -am test-compile -DskipTests -Dcheckstyle.skip -Dspotbugs.skip -Drat.skip -Dmaven.repo.local=$BENCH_CACHE/m2 dependency:go-offline \
           && mvn -B -o -q -pl zookeeper-server -am test-compile -DskipTests -Dcheckstyle.skip -Dspotbugs.skip -Drat.skip -Dmaven.repo.local=$BENCH_CACHE/m2; }
    rc=$?; find . -name target -type d -prune -exec rm -rf {} +; echo "RESULT $sys $rev rc=$rc"; exit $rc ;;
  etcd-raft|cometbft)
    go mod download || exit 1
    GOPROXY=off GOFLAGS=-mod=mod go test -count=1 -run '^$' ./... > /dev/null; rc=$?
    echo "RESULT $sys $rev rc=$rc go=$(go env GOVERSION)"; exit $rc ;;
  *)
    [ -f Cargo.lock ] || cargo generate-lockfile || exit 1
    cargo fetch || exit 1
    case $sys in openraft) pkg="-p openraft";; tokio) pkg="--manifest-path tokio/Cargo.toml --features full";; *) pkg="--workspace";; esac
    CARGO_NET_OFFLINE=true cargo test $pkg --no-run -q; rc=$?
    rm -rf "$CARGO_TARGET_DIR"; echo "RESULT $sys $rev rc=$rc toolchain=${RUSTUP_TOOLCHAIN:-file}"; exit $rc ;;
esac
