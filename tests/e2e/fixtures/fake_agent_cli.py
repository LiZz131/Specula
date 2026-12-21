"""A fake native agent CLI (claude, codex, copilot, ...) for tests that run the real adapters.

The test installs it on PATH under the CLI's own name and sets FAKE_CLI_AGENT to
the agent. It answers the probes Specular and the adapters send before a task
(version, help text, quota, plugin and feature lists). For a task it records
its arguments and input in FAKE_CLI_CALLS, writes the deliverables of the phase
in SPECULAR_PHASE, and prints a successful run in the agent's event format:
the session start, a final reply, and the end of the run. It never calls a
model and performs no verification.

FAKE_CLI_INTERRUPT changes the first run of a task: "transient" fails it the way
a dropped connection does, "hang" never ends it (the test interrupts Specular).
FAKE_CLI_VERDICT is the verdict a confirmation turn reports (default DROPPED).
"""

import json
import os
import re
import sys
import time

SESSION = os.environ.get("FAKE_CLI_SESSION", "019f0000-0000-7000-8000-000000000000")
REPLY = "__REPLY__"


def events(agent: str) -> list[dict[str, object]]:
    """A successful run as the CLI prints it, one JSON event per line; REPLY marks the final reply."""
    text_block = [{"type": "text", "text": REPLY}]
    runs: dict[str, list[dict[str, object]]] = {
        "agy": [
            {"conversation_id": SESSION},
            {
                "event": "step_update",
                "step_update": {"step_type": "agent_response", "text_delta": REPLY, "state": "DONE"},
            },
            {"event": "result", "result": {"conversation_id": SESSION, "status": "SUCCESS"}},
        ],
        "claude-code": [
            {"type": "system", "subtype": "init", "session_id": SESSION},
            {"type": "assistant", "message": {"content": text_block}},
            {
                "type": "result",
                "result": REPLY,
                "total_cost_usd": 0,
                "num_turns": 1,
                "duration_ms": 1,
                "stop_reason": "end_turn",
                "session_id": SESSION,
                "usage": {},
                "modelUsage": {},
            },
        ],
        "codex": [
            {"type": "thread.started", "thread_id": SESSION},
            {"type": "item.completed", "item": {"type": "agent_message", "text": REPLY}},
            {"type": "turn.completed", "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}},
        ],
        "copilot-cli": [
            {"type": "session.start", "data": {"sessionId": SESSION}},
            {"type": "assistant.message", "data": {"content": REPLY}},
            {"type": "result", "sessionId": SESSION, "exitCode": 0, "usage": {}},
        ],
        "cursor-cli": [
            {"type": "system", "subtype": "init", "session_id": SESSION},
            {"type": "assistant", "message": {"content": text_block}},
            {"type": "result", "subtype": "success", "result": REPLY, "session_id": SESSION},
        ],
        "kiro-cli": [
            {"type": "runStarted", "data": {"payloadSchema": "acp", "acpProtocolVersion": 1, "engine": "v3"}},
            {"type": "sessionUpdate", "data": {"sessionId": SESSION, "update": {"sessionUpdate": "plan"}}},
            {
                "type": "sessionUpdate",
                "data": {
                    "sessionId": SESSION,
                    "update": {"sessionUpdate": "agent_message_chunk", "content": text_block[0]},
                },
            },
            {
                "type": "runFinished",
                "data": {"sessionId": SESSION, "status": "success", "stopReason": "end_turn", "finalText": REPLY},
            },
        ],
        "opencode": [
            {"type": "step_start", "sessionID": SESSION},
            {"type": "text", "sessionID": SESSION, "part": {"type": "text", "text": REPLY}},
            {"type": "step_finish", "sessionID": SESSION, "part": {"reason": "stop", "tokens": {}, "cost": 0}},
        ],
        "pi": [
            {"type": "session", "id": SESSION},
            {"type": "message_end", "message": {"role": "assistant", "content": text_block, "stopReason": "stop"}},
        ],
    }
    return runs[agent]


def put(work: str, name: str, text: str, replace: bool = False) -> None:
    path = os.path.join(work, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if replace or not os.path.exists(path):
        with open(path, "w") as stream:
            stream.write(text)


def classify(work: str) -> None:
    """Rate every entry of confirmed-bugs.md: High for a reproduced bug, none otherwise."""
    with open(os.path.join(work, "confirmed-bugs.md")) as stream:
        rows = [
            [cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in stream
            if re.match(r"^\|\s*\d+\s*\|", line)
        ]
    bugs = [row for row in rows if row[2].startswith("REPRODUCED")]
    summary = [
        f"- Total entries: {len(rows)}",
        f"- Reproduced bugs: {len(bugs)}",
        "- Severity-bearing findings: 0",
        "- Critical: 0",
        f"- High: {len(bugs)}",
        "- Medium: 0",
        "- Low: 0",
        f"- No-severity dispositions: {len(rows) - len(bugs)}",
    ]
    table = [
        "| Entry | Finding | Status | Severity | Reasoning |",
        "|-------|---------|--------|----------|-----------|",
    ]
    table += [
        f"| {row[0]} | {row[1]} | {row[2]} | {'High' if row in bugs else '—'} | Fixture reasoning. |" for row in rows
    ]
    report = "# Severity Classification — target\n\n## Summary\n\n" + "\n".join(summary)
    put(work, "bug-severity.md", report + "\n\n## Per-entry classification\n\n" + "\n".join(table) + "\n", True)
    listed = "".join(f"- **{row[1]}: Fixture** — Status: {row[2]}. Fixture evidence only.\n" for row in bugs)
    put(
        work,
        ".summary-findings.md",
        f"{len(bugs)} fixture findings.\n\n## Findings\n\n{listed}- Other dispositions: {len(rows) - len(bugs)}.\n\n"
        "## Validation limits\n\nFixture only; no semantic validation was performed.\n",
        True,
    )


def work_on(task: str) -> str:
    """Write the deliverables of the current phase; return the final reply."""
    phase = os.environ["SPECULAR_PHASE"]
    work = os.environ["SPECULAR_WORK_DIR"]
    if phase == "code_analysis":
        put(work, "modeling-brief.md", "# Modeling brief\n\nOne scenario.\n")
        put(work, "analysis-report.md", "Report.\n")
    elif phase == "spec_generation":
        for name in ("base.tla", "MC.tla", "Trace.tla", "instrumentation-spec.md"):
            put(work, "spec/" + name, "fixture model\n")
    elif phase == "harness_generation":
        put(work, "harness/run.sh", "#!/bin/sh\n")
        put(work, "traces/fixture.ndjson", '{"event":"fixture"}\n')
    elif phase == "spec_validation":
        put(work, "spec/bug-report.md", "# Fixture report\nValidation remains unverified.\n")
        findings = {"schema_version": "2", "system": "footest", "generated_by": "validation-workflow"}
        put(work, "spec/findings.json", json.dumps({**findings, "workflow_complete": True, "findings": []}) + "\n")
        put(work, "spec/changelog.md", "# Fixture validation limits\nMC was not run by this fixture.\n")
    elif "Consolidate + dedup" in task:
        candidates = [
            {
                "id": f"CR-{n}",
                "title": f"Candidate {n}",
                "source": "code-review",
                "scenario": f"Scenario {n}",
                "severity": "High",
                "invariant": None,
                "config": None,
                "counterexample": None,
                "affected_code": ["main.go:1"],
                "summary": "A fixture code-review candidate.",
            }
            for n in (1, 2)
        ]
        put(work, "spec/candidates.json", json.dumps({"generated_by": "consolidate", "findings": candidates}), True)
    elif phase == "bug_confirmation_turn":
        finding = re.search(r"\b(CR-\d+)\b", task)
        status = os.environ.get("FAKE_CLI_VERDICT", "DROPPED")
        novelty = "KNOWN (cite: fixture)"
        if status == "REPRODUCED" and finding:
            put(work, f"repro/test_bug{finding[1]}_fixture.py", "print('fixture evidence')\n")
            novelty = "NEW"
        return f"VERDICT: {status}\n- **Source**: Code Review\n- **Novelty**: {novelty}\n\nFixture investigation and evidence.\n"
    elif phase == "bug_classification":
        classify(work)
    return "Done. Every deliverable is written."


def main(agent: str, args: list[str]) -> int:
    if "/usage" in args:
        return 1  # quota unknown: Specular proceeds
    if args[:1] == ["--version"]:
        print("1.0.0")
    elif args[:1] == ["--help"]:
        print("--autopilot --additional-mcp-config --output-format --resume --session-id")
    elif args[:2] == ["features", "list"]:
        print("code_mode    under development    false")
    elif args[:2] == ["plugin", "list"]:
        print(json.dumps({"installed": [{"name": "specular", "installed": True, "enabled": True}]}))
    else:
        calls = os.environ["FAKE_CLI_CALLS"]
        task = " ".join(args) + "\n" + sys.stdin.read()
        with open(calls, "a") as stream:
            stream.write(json.dumps({"phase": os.environ.get("SPECULAR_PHASE"), "task": task}) + "\n")
        run = events(agent)
        # The events before the final reply start the run and name its session.
        start = next(n for n, event in enumerate(run) if json.dumps(REPLY) in json.dumps(event))
        for event in run[:start]:
            print(json.dumps(event), flush=True)
        with open(calls) as stream:
            first = sum(1 for _ in stream) == 1
        interrupt = os.environ.get("FAKE_CLI_INTERRUPT")
        if first and interrupt == "transient":
            print("Error: connect ECONNRESET", file=sys.stderr)
            return 1
        if first and interrupt == "hang":
            open(calls + ".hung", "w").close()
            time.sleep(600)
        reply = work_on(task)
        if "--output-last-message" in args:
            with open(args[args.index("--output-last-message") + 1], "w") as stream:
                stream.write(reply)
        for event in run[start:]:
            print(json.dumps(event).replace(json.dumps(REPLY), json.dumps(reply)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(os.environ["FAKE_CLI_AGENT"], sys.argv[1:]))
