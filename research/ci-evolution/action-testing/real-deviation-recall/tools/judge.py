#!/usr/bin/python3
"""Grade the finished runs of one dataset with one blind judge session.

    judge.py DATASET [--runs ARM-REP ...] [--tag NAME]

Runs are shown under random names; the mapping is kept in judge/DATASET[-TAG]/names.json.
Output: judge/DATASET[-TAG]/work/out/verdicts.json, plus the judge's transcript and cost.
"""
import argparse
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as R  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--runs", nargs="*")
    ap.add_argument("--tag", default="")
    ap.add_argument("--pool", action="store_true", help="held-out: no answer key; verify and pool reported deviations")
    ap.add_argument("--false-claims", action="store_true", help="also list reported behavioral deviations that are not real")
    a = ap.parse_args()
    d = R.dataset(a.dataset)
    base = R.E / "runs" / a.dataset
    names = a.runs or sorted(p.name for p in base.iterdir() if (p / "result.json").exists()
                             and json.loads((p / "result.json").read_text()).get("status") == "finished")
    jdir = R.E / "judge" / (a.dataset + (f"-{a.tag}" if a.tag else ""))
    if jdir.exists():
        sys.exit(f"{jdir} exists")
    work = jdir / "work"
    (work / "out").mkdir(parents=True)
    (jdir / "state/tmp").mkdir(parents=True)
    ds = R.ds_dir(a.dataset)
    (work / "key").mkdir()
    if a.pool:
        grades = json.loads((R.E / "keygrade" / a.dataset / "work/out/grades.json").read_text())
        checks = {c["id"]: c for c in json.loads((R.E / "keygrade" / a.dataset / "work/checks.json").read_text())}
        verified = [dict(checks[k], provisional_result=v.get("result")) for k, v in grades.items() if v.get("pass") is True and k in checks]
        (work / "key/verified-checks.json").write_text(json.dumps(verified, indent=1) + "\n")
    else:
        shutil.copy(ds / "answer-key.md", work / "key/answer-key.md")
    (work / "case").mkdir()
    for n in ("old-spec", "new-spec"):
        shutil.copytree(ds / n, work / "case" / n)
    for n in ("update.patch", "model-scope.md"):
        shutil.copy(ds / n, work / "case" / n)
    for side in ("old", "new"):
        shutil.copytree(R.E / "src" / d["system"] / d[side], work / "source" / side, symlinks=True)
    (work / "tools").mkdir()
    for jar in ("tla2tools.jar", "CommunityModules.jar"):
        shutil.copy(R.E / "tools/tla" / jar, work / "tools" / jar)
    rng = random.Random()
    mapping = {}
    for name in names:
        blind = "run-" + "".join(rng.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(5))
        mapping[blind] = name
        src = base / name / "work/out"
        dst = work / "runs" / blind
        dst.mkdir(parents=True)
        for f in ("report.md", "results.json"):
            if (src / f).exists():
                shutil.copy(src / f, dst / f)
        rep = src / "repaired-spec"
        if rep.is_dir() and any(rep.iterdir()):
            shutil.copytree(rep, dst / "repaired-spec", symlinks=True)
            diff = subprocess.run(["diff", "-ruN", str(ds / "new-spec"), str(rep)], capture_output=True, text=True).stdout
            diff = diff.replace(str(ds / "new-spec"), "provisional").replace(str(rep), "repaired")
            (dst / "repair.diff").write_text(diff)
    (jdir / "names.json").write_text(json.dumps(mapping, indent=1) + "\n")
    (work / "TASK.md").write_text((R.E / "prompts" / (("judge-pool" if a.pool else "judge") + ("-fc" if a.false_claims else "") + ".md")).read_text())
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
    res = R.summarize(jdir, [jdir / "agent.jsonl"])
    res.update(exit=rc, wall_seconds=round(time.time() - start), verdicts=(work / "out/verdicts.json").exists())
    (jdir / "result.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"judge {a.dataset}: exit {rc}, ${res['cost_usd']}, verdicts={'yes' if res['verdicts'] else 'MISSING'}")


if __name__ == "__main__":
    main()
