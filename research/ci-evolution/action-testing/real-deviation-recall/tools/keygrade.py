#!/usr/bin/python3
"""Grade the CI-bench checks of one held-out case against its provisional spec (answer-key construction).

    keygrade.py CASE_ID
Output: keygrade/CASE_ID/work/out/grades.json, transcript, cost.
"""
import json, shutil, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as R  # noqa: E402

cid = sys.argv[1]
H = R.E / "heldout" / cid
jdir = R.E / "keygrade" / cid
bid = json.loads((H / "case.json").read_text()).get("id", cid)  # CI-bench case id (dataset dirs like zk002v0 reuse B002)
if jdir.exists():
    sys.exit(f"{jdir} exists")
work = jdir / "work"
(work / "out").mkdir(parents=True)
(work / "scratch").mkdir()
(jdir / "state/tmp").mkdir(parents=True)
inp = Path.home() / "ci-bench-expand/cases" / bid / "input"
shutil.copytree(inp, work / "case", symlinks=True)
shutil.copytree(H / "new-spec", work / "provisional")
ans = json.loads((Path.home() / "ci-bench-expand/repo/answers" / f"{bid}.json").read_text())
checks = [c for c in ans["checks"] if c["kind"] in ("behavior", "unchanged")]
(work / "checks.json").write_text(json.dumps(checks, indent=1) + "\n")
ev = Path.home() / "ci-bench-expand/out/evidence" / bid
if ev.is_dir():
    shutil.copytree(ev, work / "evidence", symlinks=True)
else:
    (work / "evidence").mkdir()
(work / "tools").mkdir()
for jar in ("tla2tools.jar", "CommunityModules.jar"):
    shutil.copy(R.E / "tools/tla" / jar, work / "tools" / jar)
(work / "TASK.md").write_text((R.E / "prompts/keygrade.md").read_text())
(jdir / "settings.json").write_text(json.dumps(dict(R.SETTINGS, model="claude-opus-5-5"), indent=1) + "\n")
claude = f"{R.HOME}/.local/bin/claude"
flags = ("-p --dangerously-skip-permissions --model claude-opus-5-5 --output-format stream-json --verbose "
         "--strict-mcp-config --mcp-config '{\"mcpServers\":{}}' --disallowedTools WebSearch WebFetch")
cmd = [str(R.CI / "bin/sbx"), "--tmp", str(jdir / "state/tmp"), "--bind", str(work), R.WORK,
       "--claude-profile", str(Path.home() / ".claude"), str(jdir / "state/claude"),
       "--claude-settings", str(jdir / "settings.json"), "--net-allow", str(jdir / "proxy.sock"),
       "--chdir", R.WORK, "--", "bash", "-c", f"cd {R.WORK}; exec {claude} {flags} < TASK.md"]
env = {"HOME": R.HOME, "USER": "ubuntu", "LANG": "C.UTF-8", "TERM": "dumb", "TMPDIR": "/tmp",
       "PATH": f"{R.HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
       "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
       "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "ANTHROPIC_MODEL": "claude-opus-5-5"}
start = time.time()
with R.benchlib.proxy(jdir / "proxy.sock", jdir / "proxy.log", R.benchlib.PROVIDER):
    with open(jdir / "agent.jsonl", "wb") as out, open(jdir / "agent.err", "wb") as err:
        rc = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err).returncode
R.remove_tlc_states(work)
res = R.summarize(jdir, [jdir / "agent.jsonl"])
res.update(exit=rc, wall_seconds=round(time.time() - start), grades=(work / "out/grades.json").exists())
(jdir / "result.json").write_text(json.dumps(res, indent=1) + "\n")
print(f"keygrade {cid}: exit {rc}, ${res['cost_usd']}, grades={'yes' if res['grades'] else 'MISSING'}")
