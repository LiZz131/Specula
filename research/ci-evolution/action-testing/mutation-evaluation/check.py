"""Check the archived V02 patches and summarize the recorded detection matrix."""

import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
FRAMEWORK = HERE.parents[1] / "etcd-v0-v3/agent-runs/action-framework-final"
BASE_SHA256 = "45105c68d53c632951511dec7817e8fd698c3be43cd05a6f3d4fec5d438f1c30"
ROUTES = ("action-test:code-to-model", "action-test:model-to-code", "trace-validation")


def check_patches(jar):
    base = (FRAMEWORK / "versions/V02/spec/base.tla").read_bytes()
    if hashlib.sha256(base).hexdigest() != BASE_SHA256:
        raise ValueError("The V02 model differs from the one used for this evaluation")
    mutations = json.loads((HERE / "mutants.json").read_text(encoding="utf-8"))
    ids = {f"M{n:02}" for n in range(1, 14)}
    patches = {p.stem: p for p in (HERE / "patches").glob("*.diff")}
    if len(mutations) != len(ids) or {m["id"] for m in mutations} != ids or patches.keys() != ids:
        raise ValueError("Expected one definition and one patch for each of M01 through M13")

    for mutation in mutations:
        name = mutation["id"]
        old, new = mutation["old"].encode(), mutation["new"].encode()
        if old == new or base.count(old) != 1:
            raise ValueError(f"{name} must change exactly one occurrence")
        with TemporaryDirectory() as work:
            target = Path(work) / "base.tla"
            target.write_bytes(base)
            subprocess.run(["git", "apply", patches[name]], cwd=work, check=True)
            if target.read_bytes() != base.replace(old, new):
                raise ValueError(f"{name} disagrees with mutants.json")
            if jar:
                result = subprocess.run(
                    ["java", "-cp", jar, "tla2sany.SANY", "base.tla"],
                    cwd=work,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                if (
                    result.returncode
                    or "Semantic processing of module base" not in result.stdout
                    or "*** Errors:" in result.stdout
                    or "Semantic errors" in result.stdout
                ):
                    raise ValueError(f"SANY failed on {name}\n{result.stdout}")
    print(f"Verified {len(ids)} patches" + (" and parsed all models with SANY" if jar else ""))
    return ids


def summarize(ids):
    matrix = {}
    with (HERE / "results.tsv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row["mutant"] == "H00":
                continue
            key = row["mutant"], row["check"]
            if key in matrix or row["detected"] not in ("yes", "no"):
                raise ValueError(f"Duplicate or invalid result for {key}")
            matrix[key] = row["detected"] == "yes"
    if matrix.keys() != {(name, route) for name in ids for route in ROUTES}:
        raise ValueError("Detection matrix does not match the patches and routes")
    hits = {route: {name for name in ids if matrix[name, route]} for route in ROUTES}
    hits["either action direction"] = hits[ROUTES[0]] | hits[ROUTES[1]]
    for route, names in hits.items():
        print(f"{route}  {len(names)}/{len(ids)}  {' '.join(sorted(names))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tla2tools", type=Path, help="Parse the models using this tla2tools.jar")
    args = parser.parse_args()
    summarize(check_patches(args.tla2tools.resolve(strict=True) if args.tla2tools else None))
