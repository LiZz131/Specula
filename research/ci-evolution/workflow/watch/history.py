"""Preserve individual runs. The concise view groups only identical observations."""

import csv
import hashlib
import json
from collections import defaultdict


def read(path):
    if not path.is_file():
        return {}
    return json.loads(path.read_text())


def trace_key(path):
    if not path.is_file():
        return None
    try:
        states = read(path)["counterexample"]["state"]
        if not isinstance(states, list) or not states:
            return None
        return hashlib.sha256(json.dumps(states, sort_keys=True).encode()).hexdigest()
    except (ValueError, TypeError, KeyError):
        return None


def history(logs):
    calls, groups, paths = [], defaultdict(list), defaultdict(list)
    inventory = read(logs.parent / "obligations.json")
    required = {name for entry in inventory.values() for name in entry.get("invariants", [])}
    original = {p.name: p.read_bytes() for p in (logs.parent / "spec").glob("*.tla")}
    observed = set()
    for folder in sorted((p for p in logs.iterdir() if p.name.isdigit()), key=lambda p: int(p.name)):
        result = read(folder / "result.json")
        evidence = read(folder / "coverage.json")
        command = read(folder / "command.json")
        # A control on the old spec cannot close an obligation of the candidate.
        files = folder / "files"
        candidate = (files / "base.tla").is_file() and all(
            (files / name).is_file() and (files / name).read_bytes() == body for name, body in original.items()
        )
        if candidate and not evidence.get("invalid"):
            observed.update(n for n, seen in evidence.get("results", {}).items() if seen)
        key = trace_key(folder / "trace.json")
        if key:
            paths[key].append(folder.name)
        calls.append(
            dict(
                number=folder.name,
                result=result,
                evidence=evidence,
                candidate=candidate,
                arguments=command.get("arguments"),
            )
        )
        for label, request in evidence.get("requests", {}).items():
            group = (label, request["predicate"], tuple(sorted(set(request["properties"]))))
            detail = evidence["scenarios"][label]
            groups[group].append(
                dict(
                    number=folder.name,
                    status=detail["status"],
                    failed=detail["failed"],
                    timeout=evidence["timed_out"],
                    invalid=evidence["invalid"],
                    candidate=candidate,
                )
            )
    missing_groups = [
        f"{i}/{label}"
        for i, ((label, _, _), runs) in enumerate(groups.items(), 1)
        if not any(r["status"] == "EVALUATED" and r["candidate"] for r in runs)
    ]
    return dict(
        calls=calls,
        missing_groups=missing_groups,
        identical_states=[ns for ns in paths.values() if len(ns) > 1],
        missing_invariants=sorted(required - observed),
        groups=[dict(label=k[0], predicate=k[1], properties=k[2], runs=v) for k, v in groups.items()],
    )


def summarize(summary):
    counts = defaultdict(list)
    for call in summary["calls"]:
        res, ev = call["result"], call["evidence"]
        if not res:
            counts["incomplete"].append(call["number"])
            continue
        if res["timeout"]:
            counts["timeout"].append(call["number"])
        if res.get("error") or ev.get("invalid"):
            counts["error"].append(call["number"])
        elif not ev:
            counts["unmonitored"].append(call["number"])
        for name in res["violations"]:
            counts[f"violation {name}"].append(call["number"])
    lines = [
        f"{len(summary['calls'])} calls, {len(summary['groups'])} scenario definitions. See .runs/evidence.csv and .runs/report.json"
    ]
    lines.extend(f"{k} {','.join(v)}" for k, v in counts.items())
    if summary["missing_invariants"]:
        lines.append("Missing candidate invariant returns: " + ", ".join(summary["missing_invariants"]))
    if summary["missing_groups"]:
        lines.append("Without joint candidate evidence: " + ", ".join(summary["missing_groups"]))
    for ids in summary["identical_states"]:
        lines.append("Identical recorded states: " + ", ".join(ids))
    by_outcome = defaultdict(list)
    for i, group in enumerate(summary["groups"], 1):
        outcomes = defaultdict(list)
        for run in group["runs"]:
            status = run["status"]
            if run["failed"] and not run["invalid"]:
                status += " FALSE=" + ",".join(run["failed"])
            if run["timeout"]:
                status += " partial"
            if not run["candidate"]:
                status += " different-input"
            outcomes[status].append(run["number"])
        detail = " | ".join(f"{status} {','.join(ids)}" for status, ids in outcomes.items())
        by_outcome[detail].append(f"{i}/{group['label']}")
    lines.extend(grouped(by_outcome))
    return "\n".join(lines)


def grouped(by_outcome):
    return [f"{status}  {', '.join(names)}" for status, names in by_outcome.items()]


def report(logs, summary=None):
    if summary is None:
        summary = history(logs)
    (logs / "report.json").write_text(json.dumps(summary, indent=2) + "\n")
    ids = {(g["label"], g["predicate"], tuple(g["properties"])): i for i, g in enumerate(summary["groups"], 1)}
    with (logs / "evidence.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "run",
                "candidate_modules",
                "timeout",
                "label",
                "group",
                "predicate",
                "invariants",
                "status",
                "joint_visit",
                "joint_level",
                "false_at_joint",
                "false_any",
                "missing",
                "no_return",
            ]
        )
        for call in summary["calls"]:
            ev = call["evidence"]
            for name, request in ev.get("requests", {}).items():
                row = ev["scenarios"][name]
                visit, level = (row["joint"] if not ev["invalid"] else None) or ("", "")
                false_at = ",".join(row["joint_false"]) if visit and "joint_false" in row else ""
                writer.writerow(
                    [
                        call["number"],
                        call["candidate"],
                        ev["timed_out"],
                        name,
                        ids[name, request["predicate"], tuple(sorted(set(request["properties"])))],
                        request["predicate"],
                        ",".join(request["properties"]),
                        row["status"],
                        visit,
                        level,
                        false_at,
                        ",".join(row["failed"]),
                        ",".join(row["missing"]),
                        ",".join(row["unreturned"]),
                    ]
                )
    return summarize(summary)
