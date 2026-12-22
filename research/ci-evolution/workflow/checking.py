"""Install a private TLC workspace and assess the evidence of a third turn."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from watch.history import history, report

HERE = Path(__file__).resolve().parent
WATCH = HERE / "watch"


def verdict(text):
    words = text.strip().lstrip("#* `\t").split(maxsplit=1)
    return words[0].strip("*`:") if words else ""


def upstream_gap(run, state):
    for role in ("model", "properties"):
        token = verdict((run / f"{role}.md").read_text())
        if token in {"NEEDS_FULL_REMODEL", "NEEDS_MODEL_REVIEW"}:
            return f"{role} reported {token}"
    if state.get("pending_repairs") or "failed" in state["checks"].values():
        return "Upstream review is outstanding"
    return None


def install(work, jar):
    if not jar or not Path(jar).is_file():
        raise ValueError("Round 3 needs TLA2TOOLS pointing to the tested tla2tools.jar")
    tools = work / "tools"
    tools.mkdir()
    (work / "work").mkdir()
    (work / ".runs").mkdir()
    for name in ("tlc", "observer.py", "history.py", "TOOLS.md"):
        shutil.copy2(WATCH / name, work / name)
    target = tools / "tla2tools.jar"
    shutil.copyfile(jar, target)
    if modules := os.getenv("TLC_COMMUNITY_MODULES"):
        shutil.copyfile(modules, tools / "CommunityModules-deps.jar")
    classes = tools / "classes"
    classes.mkdir()
    with (tools / "build.log").open("w") as log:
        subprocess.run(
            [
                "javac",
                "--add-exports",
                "java.base/jdk.internal.org.objectweb.asm=ALL-UNNAMED",
                "-cp",
                str(target),
                "-d",
                str(classes),
                str(WATCH / "CheckObserver.java"),
                str(WATCH / "WatchEvents.java"),
                str(WATCH / "ConfigList.java"),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
        manifest = tools / "agent.mf"
        manifest.write_text("Premain-Class: CheckObserver\n\n")
        subprocess.run(
            ["jar", "cfm", str(tools / "check-observer.jar"), str(manifest), "-C", str(classes), "."],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    spec = work / "spec"
    configs = sorted(spec.glob("Update*.cfg")) or sorted(spec.glob("*.cfg"))
    inventory = {}
    if configs:
        # Use the same TLC parser as the run. Keep PROPERTY outside the state monitor.
        cp = os.pathsep.join([str(classes), str(target)])
        proc = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tools}", "-cp", cp, "ConfigList"],
            input="".join(str(p.resolve()) + "\n" for p in configs),
            capture_output=True,
            text=True,
            check=True,
        )
        for line in proc.stdout.splitlines():
            if line.startswith("CFG\t"):
                _, path, invs, props = line.split("\t")
                inventory[Path(path).name] = {
                    "invariants": list(filter(None, invs.split(","))),
                    "properties": list(filter(None, props.split(","))),
                }
        for path in configs:
            inventory.setdefault(path.name, {"error": "TLC configuration was not parsed"})
    (work / "obligations.json").write_text(json.dumps(inventory, indent=2) + "\n")
    return hashlib.sha256(target.read_bytes()).hexdigest()


def finalize(work, text):
    logs = work / ".runs"
    summary = history(logs)
    report(logs, summary)
    calls = summary["calls"]
    groups = summary["groups"]
    inventory = json.loads((work / "obligations.json").read_text())
    required = {
        name for entry in inventory.values() for role in ("invariants", "properties") for name in entry.get(role, [])
    }
    review = []
    if any(entry.get("error") for entry in inventory.values()):
        review.append("Unparsed supplied configuration")
    if (text.strip().splitlines() or [""])[0].strip("#* `\t") != "CHECKED":
        review.append("Reviewer did not report CHECKED")
    if not calls:
        review.append("No TLC calls")
    if not groups:
        review.append("No measured state scenarios")
    if any(not c["result"] for c in calls):
        review.append("Incomplete invocation")
    if summary["missing_invariants"]:
        review.append("No candidate evidence for supplied invariants")
    missing = summary["missing_groups"]
    failed = [
        f"{i}/{g['label']}"
        for i, g in enumerate(groups, 1)
        if any(r["failed"] and not r["invalid"] and r["candidate"] for r in g["runs"])
    ]
    # Some candidate suites ship predicates but no configuration. Keep failures
    # actually measured by a watch even when the supplied inventory is empty.
    watched = {n for g in groups for r in g["runs"] if r["candidate"] and not r["invalid"] for n in r["failed"]}
    declared = {
        n
        for c in calls
        if c["candidate"]
        for n in c["result"].get("violations", {})
        if n in required or n == "__temporal__"
    }
    violations = sorted(watched | declared)
    if missing:
        review.append("Scenarios missing joint evidence")
    if failed or violations:
        review.append("Property violations need review")
    return dict(
        calls=len(calls),
        seconds=round(sum(c["result"].get("seconds", 0) for c in calls), 3),
        definitions=len(groups),
        missing=missing,
        failed=failed,
        violations=violations,
        missing_invariants=summary["missing_invariants"],
        review=review,
    )
