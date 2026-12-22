import sys, subprocess, shutil, json
sys.path.insert(0, '/home/ubuntu/ci-v2/at-recall/tools'); import run
from pathlib import Path
arm, ds, check = sys.argv[1], sys.argv[2], sys.argv[3]
d = run.dataset(ds); r = run.E / 'runs-smoke' / f'{ds}-{arm}'
if r.exists(): run.benchlib.rmtree(r)
run.prepare(arm, d, r)
cmd, env = run.command(arm, d, r, None)
cmd = cmd[:cmd.index('--')] + ['--', 'bash', '-c', check]
with run.benchlib.proxy(r / 'proxy.sock', r / 'proxy.log', run.benchlib.PROVIDER):
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
print(p.stdout[-2500:], p.stderr[-1500:])
run.benchlib.rmtree(r)
