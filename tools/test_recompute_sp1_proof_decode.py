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
PLONK_PROOF = "0x5a093a2f" + "00" * 960
def forge_is(script, plonk=False):
    """Run the tool with `script` (bytes) as the `forge` on PATH; return (exit code, stdout)."""
    args = [VK, PV, PLONK_PROOF, "--plonk"] if plonk else [VK, PV, PROOF]
    with tempfile.TemporaryDirectory() as d:
        stub = pathlib.Path(d, "forge"); stub.write_bytes(script)
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        # PATH holds only the stub: when a stub cannot be executed, subprocess moves on to the next
        # `forge` on PATH, and a real Foundry install (as in CI) would then answer instead.
        env = dict(os.environ, PATH=d, RECOMPUTE_KIT_CACHE=str(pathlib.Path(d, "cache")))
        r = subprocess.run([sys.executable, "-I", str(ROOT / "bin" / "recompute-sp1-proof"), *args],
                           capture_output=True, text=True, env=env, timeout=120)
        return r.returncode, r.stdout
def forge_says(out, code=None, plonk=False):
    """A stand-in forge that prints `out` and exits like real forge: 0 when every test passed, 1 when
    one failed. `code` overrides that; "KILL" makes the process die by SIGKILL after printing."""
    if code is None:
        code = 1 if '"Failure"' in out else 0
    tail = "kill -KILL $$\n" if code == "KILL" else f"exit {code}\n"
    return forge_is(("#!/bin/sh\n/bin/cat <<'JSON'\n" + out + "\nJSON\n" + tail).encode(), plonk)[0]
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
    # Structurally malformed records (pipavlo82, #93 follow-up at d0e464d): parseable JSON whose
    # records are not what forge writes must never crash into exit 1.
    ("top level is a list", json.dumps([{"test_results": {}}]), 2),
    ("suite is not an object", json.dumps({"test/Run.t.sol:Run": "x"}), 2),
    ("test_results is a list", json.dumps({"test/Run.t.sol:Run": {"test_results": ["test_verify()"]}}), 2),
    ("test_verify record is a string", suite({"test_verify()": "Failure"}), 2),
    ("setUp record is a string", suite({"setUp()": "Failure", "test_verify()": res("Success")}), 2),
    ("status is not a string", suite({"test_verify()": {"status": 1, "reason": "RK_REJECT:0x7fcdd1f4"}}), 2),
    ("record without a status", suite({"test_verify()": {"reason": "RK_REJECT:0x7fcdd1f4"}}), 2),
    ("empty object", "{}", 2),
]:
    rc = forge_says(out); check(f"stand-in forge, {name}: exit {rc} (want {want})", rc == want)

# Process status must agree with the record (pipavlo82, #93 follow-up at 4bb15e0): a Success record
# counts only when forge exited 0, an RK_REJECT failure only when it exited 1 (forge's code for a
# failed test). An abnormal termination, or a code that contradicts the record, is UNVERIFIABLE.
ok_rec = suite({"test_verify()": res("Success")})
rej_rec = suite({"test_verify()": res("Failure", "RK_REJECT:0x7fcdd1f4")})
for mode in ("groth16", "plonk"):
    for name, out, code, want in [
        ("Success record, exit 0", ok_rec, 0, 0),
        ("Success record, exit 1", ok_rec, 1, 2),
        ("Success record, exit 2", ok_rec, 2, 2),
        ("Success record, killed by SIGKILL", ok_rec, "KILL", 2),
        ("RK_REJECT record, exit 1", rej_rec, 1, 1),
        ("RK_REJECT record, exit 0", rej_rec, 0, 2),
        ("RK_REJECT record, exit 134", rej_rec, 134, 2),
        ("RK_REJECT record, killed by SIGKILL", rej_rec, "KILL", 2),
    ]:
        rc = forge_says(out, code, mode == "plonk"); check(f"{mode}: process status, {name}: exit {rc} (want {want})", rc == want)

# Forge present on PATH but not runnable (pipavlo82, #93 follow-up): the exec bit is set, so
# shutil.which finds it, but exec fails. That is a failure to run the check, never a rejection.
for plonk in (False, True):
    mode = "plonk" if plonk else "groth16"
    for name, script in [("interpreter missing", b"#!/nonexistent/interpreter\n"),
                         ("not an executable format", b"\x00\x01\x02 not a program\n")]:
        rc, out = forge_is(script, plonk)
        check(f"{mode}: forge present but not runnable ({name}): exit {rc} (want 2), says UNVERIFIABLE",
              rc == 2 and "UNVERIFIABLE" in out)
    # pipavlo82, #94 at 67f2039: the malformed-record paths reproduce in Plonk mode too.
    for name, out_json, want in [("test_verify record is a string", suite({"test_verify()": "Failure"}), 2),
                                 ("setUp record is a string", suite({"setUp()": "Failure"}), 2),
                                 ("genuine rejection", suite({"test_verify()": res("Failure", "RK_REJECT:0x08c379a0")}), 1),
                                 ("success", suite({"test_verify()": res("Success")}), 0)]:
        rc = forge_says(out_json, None, plonk)
        check(f"{mode}: stand-in forge, {name}: exit {rc} (want {want})", rc == want)

# Every exit 1 must carry the tool's own VERIFIED-BAD line, so a caller (the MCP wrapper) can tell a
# verdict from a crash. Re-run the genuine rejection and check the line is there.
rc, out = forge_is(("#!/bin/sh\n/bin/cat <<'JSON'\n" + suite({"test_verify()": res("Failure", "RK_REJECT:0x7fcdd1f4")}) + "\nJSON\nexit 1\n").encode())
check("genuine rejection prints the VERIFIED-BAD line", rc == 1 and "✗ VERIFIED-BAD" in out)
terminal = [ln for ln in out.splitlines() if ln.startswith(("✓ VERIFIED-GOOD", "✗ VERIFIED-BAD", "⊘ UNVERIFIABLE"))]
check("the tool prints exactly one terminal verdict line", len(terminal) == 1)

# The MCP wrapper's mapping, without the mcp package: an exit code only counts as a verdict when the
# tool printed the matching verdict line; anything else (a crash, a timeout) is unverifiable.
import ast
src = (ROOT / "mcp" / "server.py").read_text()
fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "_sp1_rc")
ns = {}; exec(compile(ast.Module([fn], []), "server.py:_sp1_rc", "exec"), ns); sp1_rc = ns["_sp1_rc"]
for name, rc, out, want in [
    ("exit 1 with VERIFIED-BAD line", 1, "✗ VERIFIED-BAD — the official verifier rejects", 1),
    ("exit 1 from a traceback", 1, "mode sp1-groth16.v0 …\n", 2),
    ("exit 0 with VERIFIED-GOOD line", 0, "✓ VERIFIED-GOOD", 0),
    ("exit 0 without the line", 0, "", 2),
    ("exit 2", 2, "⊘ UNVERIFIABLE — forge timed out", 2),
    ("timeout (no exit code)", None, "", 2),
    # both verdict lines, or a verdict line beside UNVERIFIABLE: ambiguous, whatever the exit code
    ("exit 1 with both verdict lines", 1, "✓ VERIFIED-GOOD\n✗ VERIFIED-BAD — x", 2),
    ("exit 0 with both verdict lines", 0, "✗ VERIFIED-BAD — x\n✓ VERIFIED-GOOD", 2),
    ("exit 1 with VERIFIED-BAD and UNVERIFIABLE", 1, "⊘ UNVERIFIABLE — y\n✗ VERIFIED-BAD — x", 2),
    ("exit 0 with VERIFIED-GOOD and UNVERIFIABLE", 0, "⊘ UNVERIFIABLE — y\n✓ VERIFIED-GOOD", 2),
    # pipavlo82, #93 at 5e815f8: the tool prints its terminal verdict once and exits, so a repeated
    # identical verdict line is not one clean run either.
    ("exit 0 with VERIFIED-GOOD twice", 0, "✓ VERIFIED-GOOD\n✓ VERIFIED-GOOD", 2),
    ("exit 1 with VERIFIED-BAD twice", 1, "✗ VERIFIED-BAD — x\n✗ VERIFIED-BAD — x", 2),
    ("exit 2 with UNVERIFIABLE twice", 2, "⊘ UNVERIFIABLE — y\n⊘ UNVERIFIABLE — y", 2),
    # a verdict word inside a non-terminal line does not count as a verdict line
    ("exit 0, one GOOD line plus prose mentioning VERIFIED-BAD", 0, "note: a VERIFIED-BAD would mean x\n✓ VERIFIED-GOOD", 0),
]:
    got = sp1_rc(rc, out); check(f"MCP mapping, {name}: {got} (want {want})", got == want)
print(f"{'FAIL' if fails else 'OK'}: {fails} failing check(s)")
sys.exit(1 if fails else 0)
