#!/usr/bin/env python3
from __future__ import annotations
import os, pathlib, signal, subprocess, tempfile, time

CAND='/app/planner/bin/planner'

def run_candidate(inp: pathlib.Path, out: pathlib.Path, timeout=75):
    td=out.parent
    env={'PATH':'/usr/local/bin:/usr/bin:/bin','HOME':str(td/'home'),'TMPDIR':str(td/'tmp'),'LANG':'C.UTF-8','LC_ALL':'C.UTF-8'}
    (td/'home').mkdir(exist_ok=True); (td/'tmp').mkdir(exist_ok=True)
    os.chmod(td,0o777); os.chmod(td/'home',0o777); os.chmod(td/'tmp',0o777); os.chmod(inp,0o644)
    cmd=[
        'prlimit','--cpu=60','--as=2147483648','--nproc=8','--nofile=64','--fsize=8388608','--',
        'setpriv','--reuid=65532','--regid=65532','--clear-groups','--no-new-privs',
        CAND,str(inp),str(out)
    ]
    p=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,cwd=td,env=env,start_new_session=True)
    try:
        rc=p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try: os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        p.wait(timeout=3)
        return 124
    finally:
        # Cleanup any uid-65532 process that escaped the candidate's process group.
        # Repeat briefly because an orphan can be re-parented after the main process exits.
        for _ in range(8):
            live=False
            for proc in pathlib.Path('/proc').iterdir():
                if not proc.name.isdigit(): continue
                try:
                    st=proc.stat()
                    if st.st_uid!=65532: continue
                    status=(proc/'status').read_text(errors='ignore')
                    if '\nState:\tZ' in status: continue
                    live=True
                    os.kill(int(proc.name),signal.SIGKILL)
                except (FileNotFoundError,ProcessLookupError,PermissionError):
                    pass
            if not live: break
            time.sleep(0.05)
    return rc
