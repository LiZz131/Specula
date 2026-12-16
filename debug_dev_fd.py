import os
import subprocess

r, w = os.pipe()
os.close(r)
for mode in ("w", "a", "wb"):
    try:
        f = open(f"/dev/fd/{w}", mode)
        print("inproc open", mode, "ok")
        try:
            f.write(b"x" if "b" in mode else "x")
            f.flush()
            print("inproc write ok?!")
        except OSError as e:
            print("inproc write", type(e).__name__, e)
    except OSError as e:
        print("inproc open", mode, type(e).__name__, e)
script = f"echo hi > /dev/fd/{w}; echo bash_rc=$?; python3 -c \"open('/dev/fd/{w}','w')\"; echo py_open_rc=$?"
out = subprocess.run(["bash", "-c", script], pass_fds=(w,), capture_output=True, text=True)
print("child stdout:", out.stdout)
print("child stderr:", out.stderr)
