#!/usr/bin/python3
"""Final per-arm summary: dev (answer key) and held-out (pooled), from the untagged and -guard judge dirs."""
import json
from collections import defaultdict
from pathlib import Path

E = Path(__file__).resolve().parent.parent
DEV = ["zk002", "zk010", "or011", "or012", "rr19"]
HO = ["03", "B003", "B004", "B006"]


def judged(jname):
    j = E / "judge" / jname
    v = json.loads((j / "work/out/verdicts.json").read_text())
    names = json.loads((j / "names.json").read_text())
    return v, names


def cost(ds, run):
    r = json.loads((E / "runs" / ds / run / "result.json").read_text())
    return r.get("cost_usd") or 0, (r.get("wall_seconds") or 0) / 60, r.get("segments", 1)


agg = defaultdict(lambda: defaultdict(float))
print("== dev (answer key: deviations introduced by the update)")
for ds in DEV:
    for jname in (ds, f"{ds}-guard"):
        if not (E / "judge" / jname / "work/out/verdicts.json").exists():
            continue
        v, names = judged(jname)
        for b, run in sorted(names.items(), key=lambda x: x[1]):
            arm = run.rsplit("-", 1)[0]
            items = v["runs"][b]["items"]
            found = [k for k, x in items.items() if x["verdict"] in ("found+repaired", "reported-only")]
            c, m, seg = cost(ds, run)
            g = agg[("dev", arm)]
            g["runs"] += 1; g["found"] += len(found); g["n"] += len(items); g["cost"] += c; g["min"] += m
            g["harm"] += bool(v["runs"][b]["harmful_repairs"]); g["resumed"] += seg > 1
            print(f"  {ds:6} {run:9} {len(found)}/{len(items)} {' '.join(found):24} harm={len(v['runs'][b]['harmful_repairs'])} ${c:.2f} {m:.0f}min{' (resumed)' if seg > 1 else ''}")
print("== held-out (pooled real deviations confirmed by the judge)")
for ds in HO:
    if not (E / "judge" / ds / "work/out/verdicts.json").exists():
        continue
    v, names = judged(ds)
    cls = {k: p["class"] for k, p in (v.get("pool") or {}).items()}
    print(f"  {ds}: pool {len(cls)} ({sum(c == 'introduced' for c in cls.values())} introduced)")
    for b, run in sorted(names.items(), key=lambda x: x[1]):
        arm = run.rsplit("-", 1)[0]
        items = v["runs"][b]["items"]
        fi = [k for k, x in items.items() if x["verdict"] == "found" and cls.get(k) == "introduced"]
        fh = [k for k, x in items.items() if x["verdict"] == "found" and cls.get(k) == "inherited"]
        pa = [k for k, x in items.items() if x["verdict"] == "partial"]
        c, m, seg = cost(ds, run)
        g = agg[("held-out", arm)]
        g["runs"] += 1; g["found_intro"] += len(fi); g["n_intro"] += sum(c_ == "introduced" for c_ in cls.values())
        g["found_inh"] += len(fh); g["n_inh"] += sum(c_ == "inherited" for c_ in cls.values()); g["partial"] += len(pa)
        g["cost"] += c; g["min"] += m; g["harm"] += bool(v["runs"][b]["harmful_repairs"])
        print(f"    {run:9} introduced {len(fi)} inherited {len(fh)} partial {len(pa)} harm={len(v['runs'][b]['harmful_repairs'])} ${c:.2f} {m:.0f}min")
print("== per arm")
for (part, arm), g in sorted(agg.items()):
    n = g["runs"]
    if part == "dev":
        print(f"  dev      {arm:7} runs {int(n):2}  introduced found {int(g['found'])}/{int(g['n'])} ({g['found'] / max(g['n'], 1):.0%})  "
              f"runs with harmful repair {int(g['harm'])}  ${g['cost'] / n:.2f}/run  {g['min'] / n:.0f} min/run  resumed {int(g['resumed'])}")
    else:
        print(f"  held-out {arm:7} runs {int(n):2}  introduced found {int(g['found_intro'])}/{int(g['n_intro'])}  inherited found {int(g['found_inh'])}/{int(g['n_inh'])}  "
              f"partial {int(g['partial'])}  harm runs {int(g['harm'])}  ${g['cost'] / n:.2f}/run  {g['min'] / n:.0f} min/run")
