"""Run two independent editing sessions on copies of an incremental TLA+ case."""

import argparse
import difflib
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROLES = ("model", "properties")
REPAIR_FIELDS = ("Motivation", "Problem", "Evidence", "Changes", "Impact")


def save(run, state):
    tmp = run / "run.json.tmp"
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    tmp.replace(run / "run.json")


def copy_input(src, dst):
    if src.is_symlink() or any(p.is_symlink() for p in src.rglob("*")):
        raise ValueError(f"Expected self-contained files under {src}")
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        shutil.copyfile(src, dst)


def prepare(case, run, config, model):
    for path in ("old-source", "new-source", "spec/base.tla", "model-scope.md"):
        if not (case / path).exists():
            raise ValueError(f"Missing input: {case / path}")
    if run.is_relative_to(case):
        raise ValueError("Choose a fresh output directory outside the input case")
    cfg = json.loads(config.read_text())
    if not isinstance(cfg, dict) or set(cfg) != {*ROLES, "checks"} or not isinstance(cfg["checks"], dict):
        raise ValueError("Expected model, properties and checks in the config")
    for role in ROLES:
        if not isinstance(cfg[role], list) or not all(isinstance(s, str) for s in cfg[role]):
            raise ValueError(f"Expected a list of skill paths for {role}")
    for name, command in cfg["checks"].items():
        if (
            not name.isidentifier()
            or not isinstance(command, list)
            or not command
            or not all(isinstance(s, str) for s in command)
        ):
            raise ValueError(f"Expected a named command argument list for {name}")
    run.mkdir(mode=0o700, parents=True, exist_ok=False)
    for role in ROLES:
        skills = [(config.parent / path).read_text() for path in cfg[role]]
        text = (HERE / f"{role}.md").read_text()
        (run / f"{role}.prompt.md").write_text("\n\n".join([text, *skills]))
        work = run / role
        work.mkdir()
        for name in ("old-source", "new-source", "model-scope.md"):
            copy_input(case / name, work / name)
        copy_input(case / "spec", work / "old-spec")
        if (case / "update.patch").exists():
            copy_input(case / "update.patch", work / "update.patch")
    copy_input(case / "spec", run / "model/spec")
    if (case / "assumptions.md").exists():
        copy_input(case / "assumptions.md", run / "model/prior-assumptions.md")
    return {"model": model, "config": cfg, "sessions": {}, "turns": [], "checks": {}}


def protected(work):
    """Fingerprint everything outside the current role's editing scope."""
    result = {}
    for p in work.rglob("*"):
        path = p.relative_to(work)
        if p.is_symlink():
            raise ValueError(f"Unexpected symlink {p}")
        if p.is_dir():
            continue
        if work.name == "model" and (path.parts[0] == "spec" or str(path) == "assumptions.md"):
            continue
        if work.name == "properties" and path.parent == Path("spec") and p.suffix in {".tla", ".cfg"}:
            continue
        result[path] = hashlib.sha256(p.read_bytes()).digest()
    return result


def snapshot(work):
    return {
        p.name: p.read_bytes()
        for p in (work / "spec").iterdir()
        if p.suffix in {".tla", ".cfg"} and p.is_file() and not p.is_symlink()
    }


def record_changes(run, state, turn, before, after):
    """Keep the per-turn diff outside the editor's workspace, including on a failed turn."""
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    if not changed:
        return
    with (run / f"{turn}.diff").open("x") as diff:
        for name in changed:
            lines = difflib.unified_diff(
                before.get(name, b"").decode().splitlines(keepends=True),
                after.get(name, b"").decode().splitlines(keepends=True),
                fromfile=f"a/spec/{name}" if name in before else "/dev/null",
                tofile=f"b/spec/{name}" if name in after else "/dev/null",
            )
            for line in lines:
                diff.write(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    if any(n != "Update.tla" and not fnmatch.fnmatchcase(n, "Update*.cfg") for n in changed):
        state.setdefault("pending_repairs", []).append(turn)


def record_reason(run, state, turn, report):
    pending = state.get("pending_repairs", [])
    if not pending:
        return
    fields = {}
    for line in report.splitlines():
        key, _, value = line.strip(" -*").partition(":")
        if value.strip(" *"):
            fields[key.strip("*")] = value.strip(" *")
    missing = [key for key in REPAIR_FIELDS if key not in fields]
    with (run / "model-repairs.md").open("a") as log:
        log.write(f"## {turn}\n\n")
        for name in pending:
            log.write(f"- [{name}.diff]({name}.diff)\n")
        log.write(f"\n{report}\n\n")
        if missing:
            log.write(f"Missing fields — {', '.join(missing)}\n\n")
            print("Model repair needs review. Missing", ", ".join(missing))
        else:
            pending.clear()


def edit(run, state, role, feedback=""):
    work = run / role
    before = protected(work)
    prior = state["sessions"].get(role)
    turn = f"{len(state['turns']) + 1:02}-{role}"
    state["turns"].append(turn)
    state["status"] = f"running {turn}"
    save(run, state)
    prompt = (run / f"{role}.prompt.md").read_text()
    command = [
        "codex",
        "exec",
        "--json",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--sandbox",
        "workspace-write",
        "-c",
        'approval_policy="never"',
    ]
    for feature in ("memories", "multi_agent", "apps", "plugins"):
        command.extend(["--disable", feature])
    if state["model"]:
        command += ["--model", state["model"]]
    if prior:
        command += ["resume", prior]
        prompt += "\n\nResume this role. Reread the current files before editing.\n" + feedback
    print(f"{turn} {'resume' if prior else 'start'}", flush=True)
    log = run / f"{turn}.jsonl"
    if role == "properties":
        original = snapshot(work)
        if state.get("pending_repairs"):
            prompt += "\nSupply the missing five-line repair record for the previous model changes."
    try:
        with log.open("x") as stream:
            subprocess.run([*command, "-"], input=prompt, text=True, cwd=work, stdout=stream, check=True)
    finally:
        if role == "properties":
            record_changes(run, state, turn, original, snapshot(work))
    sid, report, completed = None, "", False
    with log.open() as stream:
        for line in stream:
            event = json.loads(line)
            if event["type"] == "thread.started":
                sid = event["thread_id"]
            elif event["type"] == "item.completed" and event["item"]["type"] == "agent_message":
                report = event["item"]["text"].strip()
            elif event["type"] == "turn.completed":
                completed = True
    if not sid or not report or not completed:
        raise ValueError(f"Incomplete turn, see {log}")
    if (prior and sid != prior) or (not prior and sid in state["sessions"].values()):
        raise ValueError(f"Unexpected session for {turn}")
    if protected(work) != before:
        raise ValueError(f"{turn} modified files outside its role")
    if not (work / "spec/base.tla").read_text().strip() or not (work / "assumptions.md").read_text().strip():
        raise ValueError(f"{turn} left an empty model or assumptions file")
    if role == "properties":
        record_reason(run, state, turn, report)
    state["sessions"][role] = sid
    (run / f"{role}.md").write_text(report + "\n")
    save(run, state)


def validate(run, state):
    spec = run / "properties/spec"
    folder = run / f"checks-{len(state['turns']):02}"
    folder.mkdir()
    checks = {}
    if jar := state.get("tla2tools"):
        for name in ("base", "Update"):
            if (spec / f"{name}.tla").exists():
                checks[f"sany-{name}"] = ["java", "-cp", jar, "tla2sany.SANY", f"{name}.tla"]
    checks.update(state["config"]["checks"])
    env = os.environ.copy()
    if jar:
        env["TLA2TOOLS"] = jar
    for name, args in checks.items():
        cmd = [
            s.replace("{spec}", str(spec)).replace("{out}", str(folder / name)).replace("{research}", str(HERE.parent))
            for s in args
        ]
        log = folder / f"{name}.log"
        with log.open("w") as stream:
            result = subprocess.run(cmd, cwd=spec, stdout=stream, stderr=subprocess.STDOUT, env=env)
        failed = result.returncode != 0
        if name.startswith("sany-"):
            output = log.read_text(errors="replace")
            failed |= (
                f"Semantic processing of module {args[-1][:-4]}" not in output
                or "*** Errors:" in output
                or "Semantic errors" in output
            )
        state["checks"][name] = "failed" if failed else "completed"
        save(run, state)
        print(name, state["checks"][name], log, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("start")
    start.add_argument("case", type=Path)
    start.add_argument("run", type=Path)
    start.add_argument("--config", type=Path, default=HERE / "default.json")
    start.add_argument("--model")
    repair = commands.add_parser("repair")
    repair.add_argument("run", type=Path)
    repair.add_argument("role", choices=ROLES)
    repair.add_argument("feedback")
    args = parser.parse_args(argv)
    run = args.run.resolve()
    if args.action == "start":
        try:
            state = prepare(args.case.resolve(), run, args.config.resolve(), args.model)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        role, feedback = "model", ""
    else:
        try:
            state = json.loads((run / "run.json").read_text())
        except (OSError, ValueError) as error:
            parser.error(str(error))
        if state["status"] not in ("completed", "needs_review"):
            parser.error("Repair requires a finished pair of sessions")
        role, feedback = args.role, args.feedback
        if role not in state["sessions"]:
            parser.error(f"No {role} session to resume")
    if jar := os.getenv("TLA2TOOLS"):
        state["tla2tools"] = str(Path(jar).resolve())
    state["checks"] = {}
    try:
        if role == "model":
            edit(run, state, "model", feedback)
            target = run / "properties/spec"
            if target.exists():
                target.rename(run / f"previous-spec-{len(state['turns']):02}")
                state.pop("pending_repairs", None)
            copy_input(run / "model/spec", target)
            copy_input(run / "model/assumptions.md", run / "properties/assumptions.md")
            feedback = "The behavior model was revised. Review the fresh copy and reapply all justified property edits."
        edit(run, state, "properties", feedback)
        state["status"] = "validating"
        save(run, state)
        validate(run, state)
        review = (run / "properties.md").read_text().lstrip("#* \n").startswith("NEEDS_MODEL_REVIEW")
        review = review or state.get("pending_repairs") or "failed" in state["checks"].values()
        state["status"] = "needs_review" if review else "completed"
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        state["status"] = "failed"
        raise SystemExit(f"{error} (see {run})") from error
    finally:
        save(run, state)
    if not state["checks"]:
        print("No validation checks configured")
    print(state["status"], run / "properties/spec")
    return 2 if state["status"] == "needs_review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
