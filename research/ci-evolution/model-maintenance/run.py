"""Keep a TLA+ model true for changing code and find the bugs that a change brings in. See README.md."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKFLOW = HERE.parent / "workflow"
sys.path.append(str(WORKFLOW))

import bug_records  # noqa: E402
import evidence  # noqa: E402
import known_bugs  # noqa: E402

KINDS = {"steps": "S", "promises": "P", "components": "C", "outside": "O", "risks": "R"}
READERS = {
    "model": {"steps": ["kind", "what", "settle"]},
    "guarantees": {
        "promises": ["what", "checked_by", "settle"],
        "components": ["what", "settle"],
    },
    "risks": {"outside": ["code", "sees", "settle"], "risks": ["what", "settle"]},
}
ASKED = ("behavior", "promise", "risk", "component")
VERDICTS = ("true", "false", "sometimes", "open")
COMMANDS = {
    "claude": ["claude", "-p", "--output-format", "stream-json", "--verbose", "--strict-mcp-config"],
    "codex": ["codex", "exec", "--json", "--skip-git-repo-check", "--ignore-user-config"],
}
BUILD = ("target", "states", ".git", ".gradle", "node_modules")  # not worth a copy
LOCK = threading.Lock()


def load(path):
    return json.loads(path.read_text()) if path.exists() else {}


def save(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def say(*words):
    with LOCK:
        print(*words, flush=True)


def prompt(name, **parts):
    text = (HERE / "prompts" / f"{name}.md").read_text().strip()
    text = text.replace("{RATIONALE}", (HERE / "prompts" / "rationale.md").read_text().strip())
    for key, value in parts.items():
        text = text.replace("{" + key + "}", value)
    return text


def last_json(text, keys):
    """The last JSON object of an answer that has all KEYS."""
    for match in reversed(list(re.finditer(r"\{", text))):
        try:
            value = json.JSONDecoder().raw_decode(text[match.start() :])[0]
        except ValueError:
            continue
        if isinstance(value, dict) and set(keys) <= set(value):
            return value
    raise ValueError(f"The answer has no JSON object with {', '.join(keys)}")


# ---- one session


class Agent:
    def __init__(self, name, model, tools, effort=None):
        self.name, self.model, self.tools, self.effort = name, model, tools, effort

    def command(self, session, reading):
        command = list(COMMANDS[self.name])
        if self.model:
            command += ["--model", self.model]
        if self.name == "claude":
            # a shell also for reading: it needs half as many calls, and the prompt says what not to do
            tools = ["Read", "Grep", "Glob", "Bash"] + ([] if reading else ["Edit", "Write"])
            command += ["--tools", ",".join(tools), "--allowedTools", ",".join(tools)]
            command += ["--effort", self.effort] if self.effort else []
            return command + (["--resume", session] if session else [])
        command += ["--sandbox", "read-only" if reading else "workspace-write", "-c", 'approval_policy="never"']
        command += ["-c", f'model_reasoning_effort="{self.effort}"'] if self.effort else []
        return command + (["resume", session] if session else []) + ["-"]

    def turn(self, folder, text, reading):
        """Send TEXT to the session of FOLDER. An interrupted turn goes on in the same session."""
        state = load(folder / "session.json")
        session = state.get("id")
        interrupted = session and state.get("sent") == text
        message = "Continue the task from where you stopped." if interrupted else text
        save(folder / "session.json", {**state, "sent": text})
        answer, done = "", False
        with (folder / "events.jsonl").open("a") as log:
            process = subprocess.Popen(
                self.command(session, reading),
                cwd=folder / "work",
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            process.stdin.write(message)
            process.stdin.close()
            for line in process.stdout:
                log.write(line)
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("type")
                if kind in ("system", "thread.started") and (event.get("session_id") or event.get("thread_id")):
                    session = event.get("session_id") or event["thread_id"]
                    save(folder / "session.json", {"id": session, "sent": text})
                elif kind == "item.completed" and event["item"]["type"] == "agent_message":
                    answer = event["item"]["text"]
                elif kind == "result":
                    answer, done = event.get("result") or "", not event.get("is_error")
                elif kind == "turn.completed":
                    done = True
            process.stdout.close()
        if process.wait() or not done:
            raise RuntimeError(f"The session in {folder} broke off. Run the same command again to go on.")
        save(folder / "session.json", {"id": session, "sent": None})
        return answer


def session(agent, folder, text, setup, want, reading=False):
    """Run one session in FOLDER/work, once. WANT(work, answer) returns its result or raises what is missing."""
    result = folder / "result.json"
    if result.exists():
        return load(result)
    work = folder / "work"
    if not (folder / "session.json").exists():
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        setup(work)
    (folder / "prompt.md").write_text(text + "\n")
    say("start", folder.name)
    report = answer = agent.turn(folder, text, reading)
    for more in (True, True, False):
        try:
            value = want(work, answer)
            break
        except (OSError, ValueError, KeyError, TypeError) as error:
            if not more:
                raise RuntimeError(f"No usable result in {folder}: {error}") from error
            answer = agent.turn(folder, f"Not finished: {error}", reading)
    (folder / "report.md").write_text((answer if reading else report).strip() + "\n")
    save(result, value)
    say("done", folder.name)
    return value


# ---- workspaces


def copy_suite(source, target):
    ignored = shutil.ignore_patterns("states", "*_TTrace_*", ".*")
    shutil.copytree(source, target, ignore=ignored)


def workspace(case, spec, change=True, promises=False):
    """PROMISES: also show what the properties promise, if that was written down."""

    def setup(work):
        if change:
            shutil.copytree(case / "old-source", work / "old-source", symlinks=True)
            shutil.copyfile(case / "update.patch", work / "update.patch")
        shutil.copytree(case / "new-source", work / "new-source", symlinks=True)
        shutil.copyfile(case / "model-scope.md", work / "model-scope.md")
        copy_suite(spec, work / "spec")
        (work / "work").mkdir()
        if promises and (case / "evidence/index.json").exists():
            (work / "promises.md").write_text(evidence.overview(case / "evidence"))

    return setup


def parsed(agent, spec):
    """Raise the SANY errors of the modules in SPEC."""
    path = os.pathsep.join(str(jar) for jar in agent.tools)
    errors = []
    for module in sorted(spec.glob("*.tla")):
        command = ["java", "-cp", path, "tla2sany.SANY", module.name]
        out = subprocess.run(command, cwd=spec, capture_output=True, text=True)
        if out.returncode or "*** Errors:" in out.stdout or "Semantic errors" in out.stdout:
            errors.append(f"{module.name} does not parse:\n{out.stdout[-2000:]}")
    if errors:
        raise ValueError("\n\n".join(errors))


def tools_text(agent):
    path = os.pathsep.join(str(jar) for jar in agent.tools)
    return prompt("tools", TLC=f"java -XX:+UseParallelGC -Xmx4G -cp {path} tlc2.TLC")


def answered(work, name, key, ids, field, allowed):
    """The entries of work/work/NAME, with one of ALLOWED under FIELD for each of IDS."""
    entries = json.loads((work / "work" / name).read_text())[key]
    bad = [e.get("id") for e in entries if e.get(field) not in allowed]
    missing = sorted(set(ids) - {e.get("id") for e in entries})
    if bad or missing:
        raise ValueError(f"work/{name}: entries without a usable {field}: {bad}, missing ids: {missing}")
    return entries


def reporting(ci):
    """How the last session of a run reports bugs: as text, or for the bug record that the PR workflow uses as well."""
    origin = prompt("origin")
    if not ci:
        return "\n\n".join([origin, prompt("report")])
    return "\n\n".join([origin, prompt("records"), (WORKFLOW / "ci-bugs.md").read_text().strip()])


def reported(ci):
    """Read the bugs from the latest answer that has them. Later turns can be about something else."""
    found = {}

    def read(answer):
        if not ci:
            return {}
        try:
            found["bugs"] = bug_records.parse(answer)
        except ValueError as error:
            if not found:
                raise ValueError(f"The answer is not the JSON object of the final report: {error}") from error
        return found

    return read


def together(jobs):
    """Run the jobs at the same time. All of them finish before the first error is raised."""
    with ThreadPoolExecutor(len(jobs)) as pool:
        running = [pool.submit(job) for job in jobs]
    return [job.result() for job in running]


# ---- the evidence


def take_target(case, work):
    """The target branch without this change, if it has changes that were not checked."""
    if (case / "main-source").exists():
        shutil.copytree(case / "main-source", work / "main-source", symlinks=True)


def take_evidence(case, work):
    """Put the evidence into WORK, or an empty one."""
    if (case / "evidence").exists():
        shutil.copytree(case / "evidence", work / "evidence")
    else:
        (work / "evidence").mkdir()
        save(work / "evidence/index.json", {"evidence": []})


def kept(work, entries, asked):
    """Raise the promises of the list, ASKED, that no promise of the store stands for. A run shows them for today only."""
    known = {entry["id"] for entry in evidence.promises(work / "evidence")}
    if lost := [e["id"] for e in entries if e["id"] in asked and not set(e.get("kept_as") or ()) & known]:
        raise ValueError(
            f"work/entries.json: {', '.join(lost)}: `kept_as` names no promise of evidence/promises.json. "
            "Add the promise with its property, or with the reason why it is out of scope."
        )


def usable(agent, work, check=True):
    """Raise what is missing in the evidence, and with CHECK also the properties that TLC does not confirm."""
    store, spec = work / "evidence", work / "spec"
    if wrong := evidence.problems(store, spec):
        raise ValueError("evidence/: " + "; ".join(wrong))
    result = evidence.check(store, spec, agent.tools) if check else {}
    if wrong := [f"{name}: {why}" for name, why in result.items() if why]:
        text = "\n".join(wrong)
        raise ValueError(f"a script cannot confirm this evidence. Repair or remove the entries:\n{text}")
    return result


# ---- a change


def needs_attention(agent, case, run):
    def want(work, answer):
        value = last_json(answer, ASKED)
        if not all(value[name] in ("yes", "no") for name in ASKED):
            raise ValueError("Answer every question with yes or no")
        return value

    value = session(agent, run / "screen", prompt("screen"), workspace(case, case / "spec"), want, reading=True)
    return any(value[name] == "yes" for name in ASKED)


def make_list(agent, case, run):
    """Three readers, one for each party that relies on the changed code. Returns the entries with ids."""

    def read(name, kinds):
        form = json.dumps({kind: [{field: "..." for field in fields}] for kind, fields in kinds.items()})
        text = prompt("list", PART=prompt(f"list-{name}"), FORMAT=form)
        want = lambda work, answer: last_json(answer, kinds)  # noqa: E731
        place = workspace(case, case / "spec", promises=True)
        return session(agent, run / f"list-{name}", text, place, want, reading=True)

    found = {}
    for value in together([lambda n=n, k=k: read(n, k) for n, k in READERS.items()]):
        found.update(value)
    entries = []
    for kind, letter in KINDS.items():
        for i, entry in enumerate(found.get(kind, []), 1):
            step = {"step": entry["kind"]} if "kind" in entry else {}
            rest = {k: v for k, v in entry.items() if k != "kind"}
            entries.append({"id": f"{letter}{i}", "kind": kind, **step, **rest})
    save(run / "list.json", {"entries": entries})
    return entries


def update(agent, case, run, ci=None):
    if not needs_attention(agent, case, run):
        short_update(agent, case, run, ci)
        return
    entries, bugs = make_list(agent, case, run), reported(ci)

    def setup(work):
        workspace(case, case / "spec", promises=True)(work)
        take_target(case, work)
        copy_suite(case / "spec", work / "old-spec")
        save(work / "list.json", {"entries": entries})
        take_evidence(case, work)
        if ci:
            (work / "known.md").write_text(known_bugs.listed(ci))

    def want(work, answer):
        found = bugs(answer)
        parsed(agent, work / "spec")
        ids = [entry["id"] for entry in entries]
        settled = answered(work, "entries.json", "entries", ids, "status", ("settled", "open"))
        kept(work, settled, [entry["id"] for entry in entries if entry["kind"] == "promises"])
        return {**found, "entries": settled, "evidence": usable(agent, work)}

    text = [prompt("update", STORE=prompt("store")), prompt("place-update"), tools_text(agent), reporting(ci)]
    result = session(agent, run / "update", "\n\n".join(text), setup, want)
    finish(run, run / "update", [entry for entry in result["entries"] if entry["status"] == "open"], ci, result)


def short_update(agent, case, run, ci):
    """The change needs no list. One session looks at it and keeps the model up to date."""
    bugs = reported(ci)

    def setup(work):
        workspace(case, case / "spec", promises=True)(work)
        take_target(case, work)
        copy_suite(case / "spec", work / "old-spec")
        take_evidence(case, work)
        if ci:
            (work / "known.md").write_text(known_bugs.listed(ci))

    def want(work, answer):
        found = bugs(answer)
        parsed(agent, work / "spec")
        # there may be no evidence yet, and a small change is no reason to begin with it
        began = (case / "evidence/promises.json").exists()
        return {**found, "evidence": usable(agent, work, check=False) if began else {}}

    text = "\n\n".join([prompt("update-simple"), prompt("place-update"), tools_text(agent), reporting(ci)])
    finish(run, run / "update", [], ci, session(agent, run / "update", text, setup, want))


# ---- the audit


def actions(spec):
    """The actions that Next reaches, in its order: names of operators, or the names that one operator gets as text."""
    text = re.sub(r"(?s)\(\*.*?\*\)|\\\*[^\n]*", "", (spec / "base.tla").read_text())
    pattern = r"(?ms)^(\w+)(?:\([^\n]*?\))? *==(.*?)(?=^\w+(?:\([^\n]*?\))? *==|^====|\Z)"
    bodies = {name: body for name, body in re.findall(pattern, text)}
    words = {name: [w for w in re.findall(r"\w+", body) if w in bodies] for name, body in bodies.items()}
    steps = {name for name, body in bodies.items() if re.search(r"\w'|\bUNCHANGED\b", body)}
    while more := {name for name, used in words.items() if name not in steps and steps & set(used)}:
        steps |= more

    def reached(name, above):
        found = []
        for part in bodies[name].split("\\/"):
            called = [word for word in re.findall(r"\w+", part) if word in steps and word not in above]
            for word in dict.fromkeys(called):
                title = re.search(rf'\b{word}\(\s*"(\w+)"', part)
                direct = re.search(r"\w'|\bUNCHANGED\b", bodies[word])
                nested = not title and not direct and "\\/" in bodies[word]
                found += reached(word, {*above, word}) if nested else [title[1] if title else word]
        return found

    return list(dict.fromkeys(reached("Next", {"Next"}))) if "Next" in steps else []


def shares(spec, parts=None):
    """What each session of an audit takes: some actions of the model, about 500 lines of it if PARTS is not given."""
    names = actions(spec)
    parts = parts or max(1, round(len((spec / "base.tla").read_text().splitlines()) / 500))
    if len(names) < parts:
        return [f"part {i} of {parts} of the actions that Next reaches, in its order" for i in range(1, parts + 1)]
    ends = [round(i * len(names) / parts) for i in range(parts + 1)]
    return [", ".join(names[start:end]) for start, end in zip(ends[:-1], ends[1:], strict=True)]


def audit(agent, case, run, parts, ci=None):
    spec, groups, bugs = case / "spec", shares(case / "spec", parts), reported(ci)

    def part(number, group):
        def notes(work, answer):
            fields = {"id", "operators", "what", "because", "held_by", "differs"}
            found = last_json(answer, ["notes"])["notes"]
            bad = [note.get("id") for note in found if not fields <= set(note)]
            if bad or not found:
                raise ValueError(f"Notes with missing fields: {bad}")
            return {"claims": [{**note, "id": f"{number}.{note['id']}"} for note in found]}

        text = prompt("audit-read", ACTIONS=group)
        place = workspace(case, spec, change=False)
        claims = session(agent, run / f"read-{number}", text, place, notes, reading=True)["claims"]

        def setup(work):
            workspace(case, spec, change=False)(work)
            save(work / "claims.json", {"claims": claims})

        def verdicts(work, answer):
            ids = [claim["id"] for claim in claims]
            return {"claims": answered(work, "claims.json", "claims", ids, "verdict", VERDICTS)}

        text = "\n\n".join([prompt("audit-settle"), prompt("place-settle"), tools_text(agent)])
        settled = session(agent, run / f"settle-{number}", text, setup, verdicts)["claims"]
        said = {claim["id"]: claim for claim in claims}
        for verdict in settled:
            claim = said.get(verdict["id"])
            if claim:
                verdict["operators"], verdict["claim"] = claim["operators"], claim["what"]
            else:
                verdict["id"] = f"{number}.{verdict['id']}"
        return settled

    settled = sum(together([lambda i=i, g=g: part(i, g) for i, g in enumerate(groups, 1)]), [])
    save(run / "verdicts.json", {"claims": settled})

    def setup(work):
        workspace(case, spec, change=False)(work)
        save(work / "verdicts.json", {"claims": settled})
        for number in range(1, len(groups) + 1):
            done = run / f"settle-{number}"
            skip = shutil.ignore_patterns(*BUILD)
            shutil.copytree(done / "work/work", work / f"evidence/{number}", ignore=skip, symlinks=True)
            shutil.copyfile(done / "report.md", work / f"evidence/{number}/report.md")
        if ci:
            (work / "known.md").write_text(known_bugs.listed(ci))

    def want(work, answer):
        found = bugs(answer)
        parsed(agent, work / "spec")
        ids = [claim["id"] for claim in settled if claim.get("matters")]
        allowed = ("repaired", "note", "refuted", "open")
        return {"claims": answered(work, "verdicts.json", "claims", ids, "status", allowed), **found}

    task = [prompt("audit-repair"), prompt("place-repair"), tools_text(agent)]
    task += [prompt("audit-records"), reporting(ci)] if ci else []
    result = session(agent, run / "repair", "\n\n".join(task), setup, want)
    keep_evidence(agent, case, run)
    finish(run, run / "repair", [claim for claim in result["claims"] if claim["status"] == "open"], ci, result)


def keep_evidence(agent, case, run):
    """Write down what an audited model promises, for a script to check at every later change. Adds missing properties."""

    def setup(work):
        workspace(case, run / "repair/work/spec", change=False)(work)
        shutil.copyfile(run / "verdicts.json", work / "verdicts.json")
        skip = shutil.ignore_patterns(*BUILD)
        for folder in sorted(run.glob("settle-*")):
            shutil.copytree(folder / "work/work", work / "files" / folder.name, ignore=skip, symlinks=True)
        take_evidence(case, work)

    def want(work, answer):
        parsed(agent, work / "spec")
        return {"evidence": usable(agent, work)}

    text = [prompt("audit-keep", STORE=prompt("store")), prompt("place-settle"), tools_text(agent)]
    session(agent, run / "keep", "\n\n".join(text), setup, want)


def finish(run, last, left, ci, result):
    """Put the results of a run where the next one and a reader look for them."""
    if (run / "spec").exists():
        shutil.rmtree(run / "spec")
    kept_spec = run / "keep/work/spec"  # an audit adds properties after its repair
    copy_suite(kept_spec if kept_spec.exists() else last / "work/spec", run / "spec")
    store = next((p for p in (last / "work/evidence", run / "keep/work/evidence") if (p / "index.json").exists()), None)
    if store:
        shutil.rmtree(run / "evidence", ignore_errors=True)
        shutil.copytree(store, run / "evidence")
    save(run / "open.json", {"entries": left})
    report = run / "report.md"
    if ci:
        verdict = bug_records.publish(run, ci, result["bugs"], review=bool(left))["verdict"]
        close(run, ci, verdict)
        report = f"{run / 'bugs.md'} ({verdict})"
    else:
        shutil.copyfile(last / "report.md", report)
    say(f"Report: {report}\nModel: {run / 'spec'}\nOpen entries: {len(left)}")


# ---- the bug record


def close(run, ci, verdict):
    """Leave the state that `workflow/run.py ignore` expects of a finished run."""
    known_bugs.mark(run)
    status = "completed" if verdict == "PASS" else "needs_review"
    save(run / "run.json", {**load(run / "run.json"), "ci": ci, "status": status})


def open_record(case, run, ci):
    """Begin the check in the bug record, or go on with it. True if the check is already recorded."""
    old = load(run / "run.json").get("ci")
    if not old:
        if known_bugs.is_empty(ci):
            count = known_bugs.start(Path(ci["directory"]), ci["pr_base"] or ci["base"], case / "spec")
            say(f"Put {count} findings of the starting model on record")
        bug_records.begin(run, ci)
        return False
    ci.update({name: old[name] for name in ("attempt", "check") if name in old})
    result = bug_records.resume(run, ci)
    if result:
        close(run, ci, result["verdict"])
    return bool(result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, words in (("audit", "check a model against its code once"), ("update", "follow one code change")):
        command = commands.add_parser(name, help=words)
        command.add_argument("case", type=Path)
        command.add_argument("run", type=Path)
        command.add_argument("--agent", choices=COMMANDS, default="claude")
        command.add_argument("--model", help="LLM for all sessions")
        command.add_argument("--effort", help="reasoning effort for all sessions")
        command.add_argument("--ci-dir", type=Path, help="bug record of one target branch, shared by all its runs")
        command.add_argument("--revision", help="revision in new-source/, needed for the bug record")
        if name == "audit":
            command.add_argument(
                "--parts", type=int, help="sessions that share the actions, default: one per 500 lines"
            )
        else:
            command.add_argument("--base", help="revision in old-source/, needed for the bug record")
            command.add_argument("--pr", type=int, help="PR number, left out for a change of the target branch")
            command.add_argument("--pr-base", help="revision of the target branch that the PR is compared with")
    args = parser.parse_args(argv)
    case, run = args.case.resolve(), args.run.resolve()
    needed = ["new-source", "spec/base.tla", "model-scope.md"]
    needed += ["old-source", "update.patch"] if args.action == "update" else []
    # main has changes that were not checked, and a bug of theirs must not be blamed on the PR
    needed += ["main-source"] if args.action == "update" and args.pr_base not in (None, args.base) else []
    if missing := [name for name in needed if not (case / name).exists()]:
        parser.error(f"Missing in {case}: {', '.join(missing)}")
    if run.is_relative_to(case):
        parser.error("Choose an output directory outside the case")
    jars = [Path(os.getenv(name, "")).resolve() for name in ("TLA2TOOLS", "TLC_COMMUNITY_MODULES") if os.getenv(name)]
    if not os.getenv("TLA2TOOLS") or not all(jar.is_file() for jar in jars):
        parser.error(
            "TLA2TOOLS has to name tla2tools.jar, TLC_COMMUNITY_MODULES the community modules if they are used"
        )
    begun = load(run / "run.json")
    if begun and (begun["action"], begun["case"]) != (args.action, str(case)):
        parser.error(f"{run} belongs to another run")
    try:
        if args.action == "audit":
            ci = bug_records.context(args.ci_dir, args.ci_dir and args.revision, args.revision, None, None)
        else:
            ci = bug_records.context(args.ci_dir, args.base, args.revision, args.pr, args.pr_base)
        if ci and any(Path(ci["directory"]).is_relative_to(root) for root in (case, run)):
            raise ValueError("Keep --ci-dir outside the case and run directories")
        before = {name: value for name, value in begun.get("ci", {}).items() if name not in ("attempt", "check")}
        if begun and before != (ci or {}):
            raise ValueError("The run was started with another bug record or revision")
        run.mkdir(parents=True, exist_ok=True)
        done = ci and open_record(case, run, ci)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.error(str(error))
    if done:
        say(f"Report: {run / 'bugs.md'}")
        return
    state = {"action": args.action, "case": str(case), "agent": args.agent, "model": args.model}
    save(run / "run.json", {**state, **({"ci": ci} if ci else {})})
    agent = Agent(args.agent, args.model, jars, args.effort)
    try:
        audit(agent, case, run, args.parts, ci) if args.action == "audit" else update(agent, case, run, ci)
    except (RuntimeError, ValueError, sqlite3.Error) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
