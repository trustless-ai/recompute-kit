#!/usr/bin/env python3
"""Gate for lean-replay-record.v0: the checker must reproduce every vector, and each negative control (a checker with
one rule disabled) must fail at least one vector. Usage: gate.py --grade   (exit 0 only when both hold)."""
from __future__ import annotations
import importlib.util, json, pathlib, sys
HERE = pathlib.Path(__file__).resolve().parent
sp = importlib.util.spec_from_file_location("lrr_checker", HERE / "checker.py")
chk = importlib.util.module_from_spec(sp); sys.modules["lrr_checker"] = chk; sp.loader.exec_module(chk)
NEGATIVE_CONTROLS = ("skip_verdict_check", "skip_count_check", "skip_hex_check", "codepoint_sort")
doc = json.loads((HERE / "lean-replay-record-v0.vectors.json").read_text(encoding="utf-8"))

def run(fault=None):
    bad = []
    for v in doc["vectors"]:
        got = chk.check(v["record"], fault)
        want = v["expect"]
        if got.get("status") != want["status"] or got.get("reason") != want.get("reason") or got.get("record_id") != want.get("record_id"):
            bad.append(v["id"])
    return bad

failures = run()
for vid in failures:
    print(f"FAIL {vid}")
print(f"{len(doc['vectors']) - len(failures)}/{len(doc['vectors'])} vectors reproduced")
ok = not failures
for fault in NEGATIVE_CONTROLS:
    caught = run(fault)
    print(f"negative control {fault}: {'caught by ' + ', '.join(caught[:3]) if caught else 'NOT CAUGHT'}")
    ok = ok and bool(caught)
sys.exit(0 if ok else 1)
