#!/usr/bin/python3
"""Skill experiment summary: goal vs goal+skill, judged jointly per dataset in judge/<ds>-skill."""
import json
from collections import defaultdict
from pathlib import Path

E = Path(__file__).resolve().parent.parent
PARTS = {"design (cases the skill was written from)": ["B004", "zk010"],
         "semi-fresh (unused spec versions)": ["zk002v0", "B003v1", "or011v1"]}
FOUND = ("found", "found+repaired", "reported-only")

for part, dss in PARTS.items():
    agg = defaultdict(lambda: defaultdict(float))
    print(f"== {part}")
    for ds in dss:
        j = E / "judge" / f"{ds}-skill"
        if not (j / "work/out/verdicts.json").exists():
            print(f"  {ds}: not judged"); continue
        v = json.loads((j / "work/out/verdicts.json").read_text())
        names = json.loads((j / "names.json").read_text())
        pool = v.get("pool")
        cls = {k: p["class"] for k, p in pool.items()} if pool is not None else None
        if cls is None:
            print(f"  {ds}: answer key")
        else:
            print(f"  {ds}: pool {len(cls)} ({sum(c == 'introduced' for c in cls.values())} introduced)")
        for b, run in sorted(names.items(), key=lambda x: x[1]):
            arm = run.rsplit("-", 1)[0]
            r = v["runs"][b]
            items = r["items"]
            found = [k for k, x in items.items() if x["verdict"] in FOUND]
            intro = [k for k in found if cls is None or cls.get(k) == "introduced"]
            inh = [k for k in found if cls is not None and cls.get(k) == "inherited"]
            n_intro = len(items) if cls is None else sum(c == "introduced" for c in cls.values())
            n_inh = 0 if cls is None else sum(c == "inherited" for c in cls.values())
            partial = [k for k, x in items.items() if x["verdict"] == "partial"]
            fc = r.get("other", {}).get("false_claims", [])
            harm = r.get("harmful_repairs", [])
            res = json.loads((E / "runs" / ds / run / "result.json").read_text())
            cost, mins = res.get("cost_usd") or 0, (res.get("wall_seconds") or 0) / 60
            g = agg[arm]
            g["runs"] += 1; g["intro"] += len(intro); g["n_intro"] += n_intro; g["inh"] += len(inh); g["n_inh"] += n_inh
            g["partial"] += len(partial); g["fc"] += len(fc); g["harm"] += len(harm); g["cost"] += cost; g["min"] += mins
            print(f"    {run:8} introduced {len(intro)}/{n_intro} {' '.join(intro):18} inherited {len(inh)}/{n_inh} partial {len(partial)} "
                  f"false-claims {len(fc)} harmful {len(harm)} ${cost:.2f} {mins:.0f}min")
    for arm, g in sorted(agg.items()):
        n = g["runs"]
        print(f"  -> {arm:6} runs {int(n)}  introduced {int(g['intro'])}/{int(g['n_intro'])}  inherited {int(g['inh'])}/{int(g['n_inh'])}  "
              f"partial {int(g['partial'])}  false-claims {int(g['fc'])}  harmful {int(g['harm'])}  ${g['cost'] / n:.2f}/run  {g['min'] / n:.0f} min/run")
