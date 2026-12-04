#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0
"""Runs bin/recompute-sp1-proof on every case in conformance/sp1-proof.vectors.json and checks the exit
code. Needs forge (Foundry) and network on first run (pinned verifier sources); without forge every
case would be UNVERIFIABLE, so the test refuses to pass rather than skip silently."""
import json, pathlib, shutil, subprocess, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
if shutil.which("forge") is None: sys.exit("forge not installed: cannot run sp1 proof vectors")
doc = json.load(open(ROOT / "conformance" / "sp1-proof.vectors.json"))
bad = 0
for c in doc["cases"]:
    r = subprocess.run([sys.executable, "-I", str(ROOT / "bin" / "recompute-sp1-proof"), c["vkey"], c["public_values"], c["proof"], *c["args"]],
                       capture_output=True, text=True, timeout=900)
    ok = r.returncode == c["expect_exit"]; bad += not ok
    print(f"{'OK ' if ok else 'BAD'} {c['id']} exit {r.returncode} (want {c['expect_exit']})  {c['name']}")
print(f"{len(doc['cases']) - bad}/{len(doc['cases'])} sp1 proof vectors")
sys.exit(1 if bad else 0)
