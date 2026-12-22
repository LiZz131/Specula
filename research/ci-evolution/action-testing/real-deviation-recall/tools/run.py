#!/usr/bin/python3
"""Run one arm of the real-deviation recall experiment on one dataset, in the sandbox, and wait for it.

    run.py ARM DATASET REP [--resume]

Arms (prompt = Bingzhuo's s04 prompt for the dataset with workspace paths adapted, see render()):
  goal     s04 baseline: goal-only, may build and run the real code
  noexec   same goal, but the sandbox has no compiler, build tool or dependencies: read code, run TLC only
  Extra arms: prompts/<arm>.extra.md is appended to the goal prompt (same environment as goal).

Run dir: runs/DATASET/ARM-REP/{work/,state/,agent.jsonl,agent.err,result.json,meta.json}. The agent sees work/ as
~/work. No time limit; a run whose transcript does not grow for STALL_MIN minutes is stopped and marked stalled.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

E = Path(__file__).resolve().parent.parent
CI = Path.home() / "ci-v2"
sys.path.insert(0, str(CI / "bin"))
import benchlib  # noqa: E402  (proxy, rmtree)

WORK = "/home/ubuntu/work"
HOME = str(Path.home())
STALL_MIN = 60
SETTINGS = {
    "autoMemoryEnabled": False, "disableClaudeAiConnectors": True, "syncClaudeAiSkills": False,
    "syncClaudeAiPlugins": False, "isolatePeerMachines": True, "crossSessionInbound": "refuse",
    "remoteControlAtStartup": False, "enabledPlugins": {}, "permissions": {"deny": ["WebSearch", "WebFetch"]},
}
SYSTEMS = {
    "zookeeper": {"cache": CI / "cache/zookeeper", "lang": "java"},
    "openraft": {"cache": CI / "cache/openraft", "lang": "rust"},
    "raft-rs": {"cache": CI / "cache/raft-rs", "lang": "rust"},
    "tokio": {"cache": CI / "cache/tokio", "lang": "rust"},
    "etcd-raft": {"cache": CI / "cache/etcd-raft", "lang": "go"},
    "cometbft": {"cache": CI / "cache/cometbft", "lang": "go"},
}
DISPLAY = {"tokio": "Tokio", "etcd-raft": "etcd Raft", "cometbft": "CometBFT", "openraft": "OpenRaft"}
# verified by tools/prep-deps.sh; or011 uses its rust-toolchain file
TOOLCHAIN = {"or012": "nightly-2025-10-01", "rr19": "1.91.1", "03": "1.95.0", "B004": "nightly-2025-10-01"}
HIDE_NOEXEC = ["/usr/lib/jvm", "/usr/bin/mvn", "/usr/share/maven", "/usr/bin/ant", "/usr/share/ant", "/usr/bin/cargo",
               "/usr/bin/rustc", "/usr/bin/rustup", "/usr/bin/rustdoc", "/usr/local/go", "/usr/bin/go", "/usr/bin/gradle",
               f"{HOME}/.cargo", f"{HOME}/.rustup", "/usr/bin/javac", "/usr/bin/jshell"]


def ds_dir(ds: str) -> Path:
    dev = E / "datasets/datasets" / ds
    return dev if dev.is_dir() else E / "heldout" / ds


def dataset(ds: str) -> dict:
    d = json.loads((ds_dir(ds) / "case.json").read_text())
    return {"ds": ds, "system": d["system"], "old": d["old_revision"], "new": d["new_revision"]}


def heldout_template(ds: str) -> str:
    """Held-out datasets have no s04 prompt: the OpenRaft s04 prompt with the system name and, for Go, the four
    language-specific phrases replaced by their Go counterparts."""
    t = (E / "datasets/prompts/s04/baseline-or011.md").read_text()
    sysname = dataset(ds)["system"]
    t = t.replace("old-to-new OpenRaft update", f"old-to-new {DISPLAY[sysname]} update")
    if SYSTEMS[sysname]["lang"] == "go":
        t = t.replace("build-only Cargo configuration", "build-only Go module configuration")
        t = t.replace("Cargo test commands need outer timeouts and --test-threads=2.", "Go test commands need outer timeouts and -p 2.")
        t = t.replace("Rust stable toolchain (cargo, rustc) in /opt/rust/bin", "Go toolchain (go) in /usr/local/go/bin")
        t = t.replace("Cargo runs offline from vendored crates in /workspace/deps/vendor; each source tree has a generated Cargo.lock.",
                      "Go modules resolve offline from the module cache in $GOMODCACHE.")
    return t


def render(arm: str, ds: str) -> str:
    src = E / "datasets/prompts/s04" / f"baseline-{json.loads((ds_dir(ds) / 'case.json').read_text()).get('prompt_from', ds)}.md"
    base = src.read_text() if src.exists() else heldout_template(json.loads((ds_dir(ds) / "case.json").read_text()).get("prompt_from", ds))
    t = base.replace("/tools/tla2tools.jar", f"{WORK}/tools/tla2tools.jar")
    t = t.replace("/tools/CommunityModules.jar", f"{WORK}/tools/CommunityModules.jar").replace("/workspace", WORK)
    t = t.replace("Rust stable toolchain (cargo, rustc) in /opt/rust/bin", "Rust toolchain (cargo, rustc) on PATH")
    t = t.replace(f"Cargo runs offline from vendored crates in {WORK}/deps/vendor;", "Cargo runs offline from the crate cache in $CARGO_HOME;")
    if arm == "noexec":
        t = re.sub(r"Both source snapshots are immutable except adding test files and build-only (Maven|Cargo|Go module) configuration\.",
                   "Both source snapshots are read-only; this environment cannot compile or run them.", t)
        t = re.sub(r" (Maven/Java test commands need outer timeouts and at most 2 parallel test forks|Cargo test commands need outer timeouts and --test-threads=2|Go test commands need outer timeouts and -p 2)\.", "", t)
        t = re.sub(r"Tools: .*?(?=TLC )", "Tools: a Java runtime for TLC only (java on PATH; no compiler, no build tools, no dependencies); ", t, flags=re.S)
        t = re.sub(r" (Maven runs offline|Cargo runs offline|Go modules resolve offline)[^\n]*", "", t)
        t = t.replace("using any method you choose.", "using any method you choose. The source code cannot be built or executed here: read it, and run TLC on the specs.")
    elif arm != "goal":
        extra = E / "prompts" / f"{arm.split('@')[0]}.extra.md"
        t = t.rstrip("\n") + "\n\n" + extra.read_text().strip() + "\n"
    return t


def prepare(arm: str, d: dict, run: Path) -> None:
    work = run / "work"
    (work / "out").mkdir(parents=True)
    (run / "state" / "tmp").mkdir(parents=True)
    for side in ("old", "new"):
        (work / side).mkdir()
        shutil.copytree(E / "src" / d["system"] / d[side], work / side / "source", symlinks=True)
        shutil.copytree(ds_dir(d["ds"]) / f"{side}-spec", work / side / "spec")
    for name in ("update.patch", "model-scope.md"):
        shutil.copy(ds_dir(d["ds"]) / name, work / name)
    (work / "tools").mkdir()
    for jar in ("tla2tools.jar", "CommunityModules.jar"):
        shutil.copy(E / "tools/tla" / jar, work / "tools" / jar)
    (work / "TASK.md").write_text(render(arm, d["ds"]))
    settings = dict(SETTINGS, model="claude-opus-5-5")
    (run / "settings.json").write_text(json.dumps(settings, indent=1) + "\n")


def command(arm: str, d: dict, run: Path, resume: str | None) -> tuple[list[str], dict]:
    sysinfo = SYSTEMS[d["system"]]
    cache = Path(os.path.realpath(sysinfo["cache"]))
    env = {"HOME": HOME, "USER": "ubuntu", "LOGNAME": "ubuntu", "SHELL": "/bin/bash", "LANG": "C.UTF-8", "TERM": "dumb",
           "TMPDIR": "/tmp", "PYTHONUNBUFFERED": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
           "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "ANTHROPIC_MODEL": "claude-opus-5-5",
           "CLAUDE_CODE_SUBAGENT_MODEL": "claude-opus-5-5"}
    sbx = [str(CI / "bin/sbx"), "--tmp", str(run / "state/tmp"), "--bind", str(run / "work"), WORK,
           "--claude-profile", str(Path.home() / ".claude"), str(run / "state/claude"),
           "--claude-settings", str(run / "settings.json"), "--net-allow", str(run / "proxy.sock")]
    if arm == "noexec":
        if not (run / "work/tools/jre").exists():
            shutil.copytree(E / "tools/jre-nocompile", run / "work/tools/jre", symlinks=True)
        env["PATH"] = f"{WORK}/tools/jre/bin:{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
        for h in HIDE_NOEXEC:
            if os.path.lexists(h):
                sbx += ["--hide", h]
    elif sysinfo["lang"] == "java":
        sbx += ["--overlay", str(cache / "m2"), str(run / "state/ovl-m2"), f"{WORK}/deps/m2"]
        (run / "work/deps/m2").mkdir(parents=True, exist_ok=True)
        jh = "/usr/lib/jvm/java-11-openjdk-amd64"
        env.update(JAVA_HOME=jh, PATH=f"{jh}/bin:{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin",
                   MAVEN_OPTS=f"-Dmaven.repo.local={WORK}/deps/m2")
    elif sysinfo["lang"] == "go":
        sbx += ["--overlay", str(cache / "gopath"), str(run / "state/ovl-gopath"), str(cache / "gopath")]
        env.update(PATH=f"/usr/local/go/bin:{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin", GOPATH=str(cache / "gopath"),
                   GOMODCACHE=str(cache / "gopath/pkg/mod"), GOCACHE="/tmp/gocache", GOFLAGS="-mod=mod -modcacherw -vet=off",
                   GOPROXY="off", GOTOOLCHAIN="auto", GOMAXPROCS="4", CGO_ENABLED="1", GONOSUMDB="*")
    else:
        for name in ("rustup", "cargo"):
            sbx += ["--overlay", str(cache / name), str(run / f"state/ovl-{name}"), str(cache / name)]
        env.update(RUSTUP_HOME=str(cache / "rustup"), CARGO_HOME=str(cache / "cargo"), CARGO_NET_OFFLINE="true",
                   PATH=f"{cache}/cargo/bin:{HOME}/.cargo/bin:{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin", CARGO_BUILD_JOBS="8",
                   CARGO_INCREMENTAL="0", CARGO_TERM_COLOR="never", RUSTFLAGS="--cap-lints=warn")
        if d["ds"] in TOOLCHAIN:
            env["RUSTUP_TOOLCHAIN"] = TOOLCHAIN[d["ds"]]
    claude = f"{HOME}/.local/bin/claude"
    flags = ("-p --dangerously-skip-permissions --model claude-opus-5-5 --output-format stream-json --verbose "
             "--strict-mcp-config --mcp-config '{\"mcpServers\":{}}' --disallowedTools WebSearch WebFetch")
    if resume:
        inner = f"cd {WORK}; exec {claude} {flags} --resume {resume} 'Continue the task from where you stopped.'"
    else:
        inner = f"cd {WORK}; exec {claude} {flags} < TASK.md"
    return sbx + ["--chdir", WORK, "--", "bash", "-c", inner], env


def session_id(path: Path) -> str | None:
    sid = None
    for line in open(path, errors="replace"):
        m = re.search(r'"session_id":\s*"([^"]+)"', line)
        if m:
            sid = m.group(1)
    return sid


def remove_tlc_states(work: Path) -> None:
    stamp = re.compile(r"^\d\d-\d\d-\d\d-\d\d-\d\d-\d\d")
    for root, dirs, _files in os.walk(work):
        for name in list(dirs):
            path = Path(root) / name
            entries = os.listdir(path) if name == "states" else []
            if entries and all(stamp.match(e) for e in entries):
                benchlib.rmtree(path)
                dirs.remove(name)


def summarize(run: Path, transcripts: list[Path]) -> dict:
    cost, turns, final, is_error = 0.0, 0, "", False
    have = False
    for t in transcripts:
        for line in open(t, errors="replace"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "result":
                have = True
                cost += d.get("total_cost_usd") or 0
                turns += d.get("num_turns") or 0
                final = (d.get("result") or "")[-1500:]
                is_error = bool(d.get("is_error"))
    return {"cost_usd": round(cost, 4) if have else None, "turns": turns, "final": final, "is_error": is_error}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("arm")
    ap.add_argument("dataset")
    ap.add_argument("rep")
    ap.add_argument("--resume", action="store_true", help="continue the run's agent session in the same work dir")
    a = ap.parse_args()
    d = dataset(a.dataset)
    run = E / "runs" / a.dataset / f"{a.arm}-{a.rep}"
    resume = None
    if a.resume:
        prior = sorted(run.glob("agent*.jsonl"), key=lambda p: p.stat().st_mtime)
        resume = session_id(prior[-1]) if prior else None
        if not resume:
            sys.exit(f"{run}: no session to resume")
        out_path = run / f"agent.{len(prior) + 1}.jsonl"
    else:
        if run.exists():
            sys.exit(f"{run} exists")
        prepare(a.arm, d, run)
        (run / "meta.json").write_text(json.dumps({"arm": a.arm, "dataset": a.dataset, "rep": a.rep, "model": "claude-opus-5-5",
                                                   "effort": "default", "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=1) + "\n")
        out_path = run / "agent.jsonl"
    cmd, env = command(a.arm, d, run, resume)
    start = time.time()
    status = "finished"
    with benchlib.proxy(run / "proxy.sock", run / "proxy.log", benchlib.PROVIDER):
        with open(out_path, "wb") as out, open(run / "agent.err", "ab") as err:
            p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            last_size, last_change = 0, time.time()
            rc = None
            while rc is None:
                try:
                    rc = p.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    size = out_path.stat().st_size
                    if size != last_size:
                        last_size, last_change = size, time.time()
                    du = subprocess.run(["du", "-sx", "--block-size=1M", str(run / "work")], capture_output=True, text=True)
                    over_disk = int((du.stdout.split() or ["0"])[0]) > 30 * 1024
                    if time.time() - last_change > STALL_MIN * 60 or over_disk:
                        status = "disk" if over_disk else "stalled"
                        os.killpg(p.pid, signal.SIGTERM)
                        time.sleep(5)
                        try:
                            os.killpg(p.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        rc = p.wait()
    remove_tlc_states(run / "work")
    for sub in (run / "state").iterdir():
        if sub.name.startswith("ovl-"):
            benchlib.rmtree(sub)
    for tgt in (run / "work").glob("*/source/target"):
        benchlib.rmtree(tgt)
    transcripts = sorted(run.glob("agent*.jsonl"), key=lambda p: p.stat().st_mtime)
    res = summarize(run, transcripts)
    prev = json.loads((run / "result.json").read_text()) if (run / "result.json").exists() else {}
    wall = prev.get("wall_seconds", 0) + round(time.time() - start)
    cut = res["is_error"] or res["cost_usd"] is None or (rc not in (0,) and status == "finished")
    if cut and status == "finished":
        status = "limit" if re.search(r"hit your .*limit|usage limit|rate limit|429|overloaded", res["final"], re.I) else "error"
    res.update(exit=rc, status=status, wall_seconds=wall, segments=len(transcripts))
    (run / "result.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"{a.dataset} {a.arm}-{a.rep}: {status} exit {rc}, {wall} s, ${res['cost_usd']}")
    sys.exit(75 if status == "limit" else 0 if status == "finished" else 76)


if __name__ == "__main__":
    main()
