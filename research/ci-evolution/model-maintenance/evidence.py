"""What the properties of a model promise, in a form that a script can check again without an LLM.

evidence/promises.json lists what users and other code may rely on. Each promise names an enabled property, or the
reason why it is out of scope. evidence/index.json has one entry for each property: TLC finds no violation of it with
its configuration, and finds one in the copy of the model that the edits in `broken` make. With `expect: violated` the
violation shows a known bug and has to be there.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AT_ONCE = max(2, (os.cpu_count() or 1) // 12)  # runs of TLC next to each other, each with four workers
RELIES = ("model", "users", "code")


def read(store):
    path = store / "index.json"
    return json.loads(path.read_text())["evidence"] if path.exists() else []


def promises(store):
    path = store / "promises.json"
    return json.loads(path.read_text())["promises"] if path.exists() else []


def repeated(entries):
    names = [entry.get("id") for entry in entries]
    return [
        f"{name}: the id is missing or used twice" for name in dict.fromkeys(names) if not name or names.count(name) > 1
    ]


def problems(store, spec):
    """What makes the store unusable, as one line each."""
    entries, found = read(store), repeated(read(store))
    for entry in entries:
        name = entry.get("id")
        if not entry.get("claim") or entry.get("relied_on_by") not in RELIES or entry.get("kind") != "property":
            found.append(f"{name}: needs claim, relied_on_by ({', '.join(RELIES)}) and kind (property)")
            continue
        found += [f"{name}: {field} is missing" for field in ("module", "config", "property") if not entry.get(field)]
        broken = entry.get("broken") or []
        if not all(isinstance(edit, dict) and {"file", "old", "new"} <= edit.keys() for edit in broken):
            found.append(f"{name}: each edit needs file, old and new")
        if not broken and entry.get("expect") != "violated":
            found.append(f"{name}: needs `broken`, the edits that make the property fail")
    if not (store / "promises.json").exists():
        return [*found, "promises.json is missing"]
    found += repeated(promises(store))
    enabled = {path.name: set(re.findall(r"\w+", path.read_text())) for path in spec.glob("*.cfg")}
    for entry in promises(store):
        if entry.get("out_of_scope"):
            continue
        if not entry.get("promise") or not entry.get("property") or not entry.get("configs"):
            found.append(f"{entry.get('id')}: needs promise, property and configs, or out_of_scope")
        elif lost := [name for name in entry["configs"] if entry["property"] not in enabled.get(name, ())]:
            found.append(f"{entry['id']}: {entry['property']} is not enabled in {', '.join(lost)}")
    return found


def overview(store):
    """The store as text for the sessions."""
    lines = ["", "## Promises", ""]
    for entry in promises(store):
        shown = f"{entry.get('property')} in {', '.join(entry.get('configs') or [])}"
        if entry.get("out_of_scope"):
            shown = f"out of scope: {entry['out_of_scope']}"
        lines.append(f"- `{entry['id']}`: {entry['promise']} (from: {entry.get('source', '')}) **{shown}**")
    lines += ["", "## Evidence", ""]
    # Nothing was checked for the new source yet, and the text says so.
    lines += [
        f"- `{e['id']}` (property, {e['config']}, relied on by {e['relied_on_by']}): {e['claim']} **not run**"
        for e in read(store)
    ]
    return "\n".join(lines) + "\n"


def break_copy(spec, edits):
    """Apply EDITS to the copy of a model in SPEC."""
    for edit in edits:
        path = (spec / edit["file"]).resolve()
        if not path.is_relative_to(spec.resolve()):
            raise ValueError(f"{edit['file']} leaves its directory")
        text = path.read_text()
        if text.count(edit["old"]) != 1:
            raise ValueError(f"the text to replace is {text.count(edit['old'])} times in {edit['file']}")
        path.write_text(text.replace(edit["old"], edit["new"]))


def tlc(module, config, spec, jars, limit):
    """Output of TLC, as far as it got in time."""
    with tempfile.TemporaryDirectory() as states:
        command = ["java", "-XX:+UseParallelGC", "-Xmx4G", "-cp", os.pathsep.join(map(str, jars)), "tlc2.TLC"]
        command += ["-workers", "4", "-metadir", states, "-noGenerateSpecTE", "-config", config, module]
        try:
            done = subprocess.run(command, cwd=spec, capture_output=True, timeout=limit)
            return done.stdout.decode(errors="replace")
        except subprocess.TimeoutExpired as late:
            return (late.stdout or b"").decode(errors="replace")


def violated(entry, spec, out):
    """True if OUT reports the property of ENTRY, False if TLC ended without an error, None otherwise, with the reason."""
    name = re.escape(entry["property"])
    if re.search(rf"\b{name}\b[^\n]*\bviolated\b", out):
        return True, ""
    if "Temporal properties were violated" in out and re.search(rf"\b{name}\b", (spec / entry["config"]).read_text()):
        return True, ""
    if "No error has been found" in out:
        return False, ""
    errors = [line for line in out.splitlines() if "rror" in line or "iolated" in line]
    return None, "\n".join(errors)[:500] or "no end in time"


def check_entry(entry, spec, out, jars, limit):
    """ "" or what is wrong. OUT: output of TLC for the configuration of ENTRY on the intact model."""
    try:
        found, why = violated(entry, spec, out)
        if entry.get("expect") == "violated":
            return "" if found else f"TLC no longer reports {entry['property']} {why}".strip()
        if found:
            return f"TLC reports {entry['property']}"
        if found is None and why != "no end in time":
            return f"TLC stopped: {why}"
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "spec"
            shutil.copytree(spec, copy, ignore=shutil.ignore_patterns("states", "*_TTrace_*"))
            break_copy(copy, entry["broken"])
            found, why = violated(entry, copy, tlc(entry["module"], entry["config"], copy, jars, limit))
        return "" if found else f"the broken copy is not reported {why}".strip()
    except (OSError, ValueError, KeyError) as error:
        return str(error)


def check(store, spec, jars, limit=900):
    """{id: "" or what is wrong}. TLC runs once for every configuration, and once more for every broken copy."""
    entries = read(store)
    configs = sorted({(entry["module"], entry["config"]) for entry in entries})
    with ThreadPoolExecutor(AT_ONCE) as pool:
        out = dict(zip(configs, pool.map(lambda c: tlc(*c, spec, jars, limit), configs), strict=True))
        found = pool.map(lambda e: check_entry(e, spec, out[e["module"], e["config"]], jars, limit), entries)
        return dict(zip([entry["id"] for entry in entries], found, strict=True))
