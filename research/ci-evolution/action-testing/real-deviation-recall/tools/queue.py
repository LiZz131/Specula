#!/usr/bin/python3
"""Run the lines of a list file ("ARM DATASET REP") with at most N at a time, gated on Claude usage.

    queue.py LIST N [--max-5h 80] [--max-7d 75]

Before each launch the usage of ~/.claude (the run account, also this conversation's) is probed (at most once per
90 s); while the 5-hour or weekly share is at or above the limit, nothing new starts. A run cut off by a usage limit
(exit 75) is resumed in its own session once usage allows. Lines appended to LIST while it runs are picked up.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

E = Path(__file__).resolve().parent.parent
PROBE = Path.home() / "osdi-ablation/lib/claude-usage.sh"


def usage(cache: dict) -> tuple[float, float]:
    if time.time() - cache.get("t", 0) < 90:
        return cache["v"]
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(Path.home() / ".claude"))
    try:
        out = subprocess.run(["bash", str(PROBE)], capture_output=True, text=True, timeout=60, env=env).stdout
        d = json.loads(out[out.index("{"):])
        v = (float(d["five_hour"]["utilization"]), float(d["seven_day"]["utilization"]))
    except Exception:
        v = cache.get("v", (100.0, 100.0))
    cache.update(t=time.time(), v=v)
    return v


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("list")
    ap.add_argument("n", type=int)
    ap.add_argument("--max-5h", type=float, default=80)
    ap.add_argument("--max-7d", type=float, default=75)
    a = ap.parse_args()
    done: set[str] = set()
    running: dict[str, tuple[subprocess.Popen, list[str]]] = {}
    pending_resume: list[list[str]] = []
    cache: dict = {}
    for l in Path(a.list).read_text().splitlines():
        j = l.split()
        rj = E / "runs" / j[1] / f"{j[0]}-{j[2]}" / "result.json" if len(j) == 3 else None
        if rj and rj.exists() and json.loads(rj.read_text()).get("status") == "limit":
            pending_resume.append(j)  # cut off by a usage limit in an earlier queue: continue its session
    log = lambda m: print(time.strftime("%H:%M:%S"), m, flush=True)  # noqa: E731
    while True:
        for key, (p, job) in list(running.items()):
            rc = p.poll()
            if rc is None:
                continue
            del running[key]
            log(f"done {key} rc={rc}")
            if rc == 75:
                pending_resume.append(job)
            else:
                done.add(key)
        lines = [l.split() for l in Path(a.list).read_text().splitlines() if l.strip() and not l.startswith("#")]
        todo = [j for j in pending_resume] + [j for j in lines if " ".join(j) not in done and " ".join(j) not in running
                                               and j not in pending_resume
                                               and not (E / "runs" / j[1] / f"{j[0]}-{j[2]}" / "result.json").exists()]
        if not todo and not running:
            log("queue empty")
            return
        if todo and len(running) < a.n:
            h5, d7 = usage(cache)
            if h5 >= a.max_5h or d7 >= a.max_7d:
                log(f"waiting: usage 5h {h5}% 7d {d7}%")
                time.sleep(300)
                continue
            job = todo[0]
            key = " ".join(job)
            resume = job in pending_resume
            if resume:
                pending_resume.remove(job)
            elif (E / "runs" / job[1] / f"{job[0]}-{job[2]}").exists():
                done.add(key)  # started earlier without a result: leave it for a manual decision
                log(f"skip {key}: run dir exists without result.json")
                continue
            cmd = [sys.executable, str(E / "tools/run.py"), *job] + (["--resume"] if resume else [])
            out = open(E / "logs" / f"{job[1]}-{job[0]}-{job[2]}.log", "a")
            running[key] = (subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL), job)
            log(f"start {key}{' (resume)' if resume else ''} usage 5h {cache['v'][0]}% 7d {cache['v'][1]}%")
            time.sleep(20)
            continue
        time.sleep(30)


if __name__ == "__main__":
    main()
