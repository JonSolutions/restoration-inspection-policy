#!/usr/bin/env python3
import json, pathlib, subprocess, tempfile
ROOT=pathlib.Path('/app')
case=ROOT/'public/case.json'; expected=json.loads((ROOT/'public/expected.json').read_text())
with tempfile.TemporaryDirectory() as td:
    out=pathlib.Path(td)/'out.json'
    cp=subprocess.run([str(ROOT/'planner/bin/planner'),str(case),str(out)],text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
    if cp.returncode!=0: raise SystemExit(cp.stderr or f'candidate exited {cp.returncode}')
    got=json.loads(out.read_text())
assert got.get('format_version')==2
assert got.get('approved_templates')==expected['approved_templates']
assert got.get('objective')==expected['objective']
assert got.get('scenario_unserved_kwh')==expected['scenario_unserved_kwh']
assert got.get('policy_sha256')==expected['policy_sha256']
print('public check passed')
