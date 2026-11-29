#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0
"""recompute-sp1-proof without forge: the FPV1 decoder and the selftest's tampered copies
(pipavlo82, PR #93 review). Runs in plain CI.

  - an FPV1 block of another schema version is not decoded (supported=False), never read as v1
  - a v1 verdict code outside 1-5 is flagged (verdict_known=False), not shown as a verdict
  - nonzero reserved bytes are flagged
  - every tampered copy differs from the original, including when the nonce byte is already 0x01
  - the runner's classification, with a stand-in `forge` on PATH: only a test_verify failure carrying
    RK_REJECT is VERIFIED-BAD; a failed setUp, a starved or unknown revert, unreadable output and a
    missing result are all UNVERIFIABLE (exit 2); success is exit 0
"""
import importlib.machinery, importlib.util, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
loader = importlib.machinery.SourceFileLoader("rsp", str(ROOT / "bin" / "recompute-sp1-proof"))
spec = importlib.util.spec_from_loader("rsp", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)

def block(schema=1, verdict=1, reserved=b"\0" * 16):
    return b"FPV1" + schema.to_bytes(2, "big") + b"\0\0" + bytes([verdict]) + b"\0" + b"\0\0" + b"\0" * 4 + b"\x11" * 96 + reserved

fails = 0
def check(name, ok):
    global fails; fails += not ok; print(f"{'ok  ' if ok else 'FAIL'} {name}")

f = m.fpv1(block()); check("v1 block decodes, verdict YES", f["supported"] and f["verdict"] == "YES" and f["verdict_known"] and f["reserved_zero"])
f = m.fpv1(block(schema=2)); check("schema 2 is not decoded as v1", f["supported"] is False and "verdict" not in f)
f = m.fpv1(block(verdict=9)); check("verdict code 9 is flagged", f["supported"] and not f["verdict_known"])
f = m.fpv1(block(verdict=0)); check("verdict code 0 is flagged", f["supported"] and not f["verdict_known"])
f = m.fpv1(block(reserved=b"\0" * 15 + b"\x01")); check("nonzero reserved bytes are flagged", not f["reserved_zero"])
check("non-FPV1 public values decode to None", m.fpv1(b"\0" * 128) is None)

vk, pv = b"\x07" * 32, block()
for nonce_byte in (0x00, 0x01, 0xff):
    proof = bytes(range(99)) + bytes([nonce_byte]) + bytes(256)
    cases = m.tamper_cases(vk, pv, proof)
    check(f"all 4 tampered copies differ (nonce byte {nonce_byte:#04x})", len(cases) == 4 and all(c != (vk, pv, proof) for c in cases.values()))
import json, os, stat, subprocess, tempfile
VK = "0x" + "07" * 32; PV = "0x" + block().hex(); PROOF = "0x4388a21c" + "00" * 352
def forge_says(out):
    with tempfile.TemporaryDirectory() as d:
        stub = pathlib.Path(d, "forge"); stub.write_text("#!/bin/sh\ncat <<'JSON'\n" + out + "\nJSON\n")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], RECOMPUTE_KIT_CACHE=str(pathlib.Path(d, "cache")))
        return subprocess.run([sys.executable, "-I", str(ROOT / "bin" / "recompute-sp1-proof"), VK, PV, PROOF],
                              capture_output=True, text=True, env=env, timeout=120).returncode
suite = lambda tests: json.dumps({"test/Run.t.sol:Run": {"test_results": tests}})
res = lambda status, reason=None: {"status": status, "reason": reason}
for name, out, want in [
    ("success", suite({"test_verify()": res("Success")}), 0),
    ("genuine rejection (RK_REJECT)", suite({"test_verify()": res("Failure", "RK_REJECT:0x7fcdd1f4")}), 1),
    ("setUp failed (e.g. out of gas deploying)", suite({"setUp()": res("Failure", "EvmError: OutOfGas")}), 2),
    ("verification starved (RK_INCONCLUSIVE:gas)", suite({"test_verify()": res("Failure", "RK_INCONCLUSIVE:gas")}), 2),
    ("unknown revert (RK_INCONCLUSIVE)", suite({"test_verify()": res("Failure", "RK_INCONCLUSIVE:0x00000000")}), 2),
    ("failure with no marker", suite({"test_verify()": res("Failure", "EvmError: Revert")}), 2),
    ("no test_verify result", suite({"constructor()": res("Failure", "OutOfGas")}), 2),
    ("unreadable output", "not json at all", 2),
    ("JSON of the wrong shape", json.dumps({"x": 1}), 2),
]:
    rc = forge_says(out); check(f"stand-in forge, {name}: exit {rc} (want {want})", rc == want)
print(f"{'FAIL' if fails else 'OK'}: {fails} failing check(s)")
sys.exit(1 if fails else 0)
