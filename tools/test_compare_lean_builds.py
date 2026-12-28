#!/usr/bin/env python3
"""bin/compare-lean-builds: the comparison must be able to fail, and say why.

Builds small synthetic Lake trees (no Lean needed) and checks each verdict and exit code:
identical builds pass; a one-byte change, a file on one side only, and a dependency built on
one side only are each caught and named with their state; a root that is not a built Lake
project, or holds no compiled files, is UNVERIFIABLE (exit 2), never a pass.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "bin" / "compare-lean-builds"


def make_build(base: Path, files: dict[str, bytes]) -> Path:
    """files: 'own/<path>' or 'pkg/<name>/<path>' -> bytes."""
    (base / ".lake" / "build").mkdir(parents=True, exist_ok=True)
    for key, data in files.items():
        if key.startswith("own/"):
            p = base / ".lake" / "build" / key[4:]
        else:
            _, name, rest = key.split("/", 2)
            p = base / ".lake" / "packages" / name / ".lake" / "build" / rest
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return base


def run(left: Path, right: Path, tmp: Path) -> tuple[int, dict]:
    out = tmp / "report.json"
    r = subprocess.run([sys.executable, str(TOOL), str(left), str(right), "--json", str(out)], capture_output=True, text=True)
    return r.returncode, (json.loads(out.read_text()) if out.exists() else {})


BASE = {
    "own/lib/lean/Lib/A.olean": b"A-public",
    "own/lib/lean/Lib/A.olean.server": b"A-server",
    "own/lib/lean/Lib/A.olean.private": b"A-private",
    "own/lib/lean/Lib/A.ilean": b'{"version":5}',
    "own/lib/lean/Lib/A.olean.hash": b"not compared",
    "pkg/mathlib/lib/lean/Mathlib/X.olean": b"X",
    "pkg/mathlib/lib/lean/Mathlib/X.ilean": b'{"version":5}',
}

failures = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    # 1. identical builds: exit 0, every compiled file "same", the .hash sidecar not compared
    left, right = make_build(t / "l1", BASE), make_build(t / "r1", BASE)
    code, rep = run(left, right, t)
    check("identical builds exit 0", code == 0, f"exit {code}")
    check("identical builds verdict IDENTICAL", rep.get("verdict") == "IDENTICAL")
    check("six compiled files compared, sidecars ignored", len(rep.get("files", [])) == 6, str(len(rep.get("files", []))))

    # 2. one byte changed in one part: exit 1, that file named as differ, the rest same
    changed = dict(BASE); changed["own/lib/lean/Lib/A.olean.private"] = b"A-privatE"
    code, rep = run(make_build(t / "l2", BASE), make_build(t / "r2", changed), t)
    differ = [f["path"] for f in rep.get("files", []) if f["state"] == "differ"]
    check("one-byte change exits 1", code == 1, f"exit {code}")
    check("one-byte change names the file", differ == ["own/lib/lean/Lib/A.olean.private"], str(differ))
    check("one-byte change keeps the other files same", rep.get("counts", {}).get("same") == 5)

    # 3. a module built on one side only: only_left, not differ
    extra = dict(BASE); extra["own/lib/lean/Lib/B.olean"] = b"B"
    code, rep = run(make_build(t / "l3", extra), make_build(t / "r3", BASE), t)
    states = {f["path"]: f["state"] for f in rep.get("files", [])}
    check("one-side module exits 1", code == 1)
    check("one-side module is only_left, not differ", states.get("own/lib/lean/Lib/B.olean") == "only_left")

    # 4. a dependency built on one side only is grouped under its package
    dep = dict(BASE); dep["pkg/PolyFun/lib/lean/PolyFun/Y.olean"] = b"Y"
    code, rep = run(make_build(t / "l4", BASE), make_build(t / "r4", dep), t)
    f = next((f for f in rep.get("files", []) if f["path"].startswith("pkg/PolyFun/")), {})
    check("one-side dependency is only_right under pkg/PolyFun", f.get("state") == "only_right" and f.get("group") == "pkg/PolyFun", str(f))

    # 5. a root that is not a built Lake project: UNVERIFIABLE, exit 2
    (t / "empty").mkdir()
    code, rep = run(t / "empty", make_build(t / "r5", BASE), t)
    check("missing .lake/build is UNVERIFIABLE (exit 2)", code == 2 and rep.get("verdict") == "UNVERIFIABLE", f"exit {code}")

    # 6. a built project with no compiled files: UNVERIFIABLE, never IDENTICAL
    code, rep = run(make_build(t / "l6", {}), make_build(t / "r6", {}), t)
    check("no compiled files on both sides is UNVERIFIABLE, not IDENTICAL", code == 2 and rep.get("verdict") == "UNVERIFIABLE", f"exit {code} {rep.get('verdict')}")

    # 7. usage error
    r = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True)
    check("no arguments is a usage error (64)", r.returncode == 64, f"exit {r.returncode}")

    # 8. every reported file carries a reason
    code, rep = run(make_build(t / "l8", extra), make_build(t / "r8", changed), t)
    check("every file carries a state and a reason", all(f.get("state") and f.get("reason") for f in rep.get("files", [])))

    # 9. Review on #111: unreadable parts of a build are UNVERIFIABLE, never skipped (needs a non-root user: root reads anything).
    import os, stat
    if os.geteuid() == 0:
        print("SKIP  9-10: running as root, permissions cannot be denied")
    else:
        changed_priv = dict(BASE); changed_priv["own/lib/lean/Lib/A.olean.private"] = b"A-private-CHANGED"
        l9, r9 = make_build(t / "l9", BASE), make_build(t / "r9", changed_priv)
        code, rep = run(l9, r9, t)
        check("control: a changed .olean.private is DIFFERENT when readable", code == 1 and rep.get("verdict") == "DIFFERENT", f"exit {code}")
        dl, dr = l9 / ".lake" / "build" / "lib" / "lean" / "Lib", r9 / ".lake" / "build" / "lib" / "lean" / "Lib"
        for d in (dl, dr): d.chmod(0)
        try:
            code, rep = run(l9, r9, t)
            sides = sorted({p.get("side") for p in rep.get("problems", [])})
            check("both subtrees unreadable: UNVERIFIABLE (exit 2), not IDENTICAL", code == 2 and rep.get("verdict") == "UNVERIFIABLE", f"exit {code} {rep.get('verdict')}")
            check("both sides and the unreadable path are reported", sides == ["left", "right"] and all("Lib" in p.get("path", "") for p in rep.get("problems", [])), str(rep.get("problems")))
        finally:
            for d in (dl, dr): d.chmod(stat.S_IRWXU)
        # 10. one unreadable FILE, with a stale IDENTICAL report already at the report path
        l10, r10 = make_build(t / "l10", BASE), make_build(t / "r10", BASE)
        code, rep = run(l10, r10, t)
        check("control: identical builds write IDENTICAL", rep.get("verdict") == "IDENTICAL")
        f = r10 / ".lake" / "build" / "lib" / "lean" / "Lib" / "A.olean"; f.chmod(0)
        try:
            code, rep = run(l10, r10, t)   # same report path: the old IDENTICAL must be replaced
            check("one unreadable file: UNVERIFIABLE (exit 2), the old IDENTICAL report replaced", code == 2 and rep.get("verdict") == "UNVERIFIABLE", f"exit {code} {rep.get('verdict')}")
        finally:
            f.chmod(stat.S_IRUSR | stat.S_IWUSR)
        # 11. a genuinely absent file in a readable tree is still only_left / only_right, not UNVERIFIABLE
        fewer = dict(BASE); del fewer["own/lib/lean/Lib/A.olean"]
        code, rep = run(make_build(t / "l11", BASE), make_build(t / "r11", fewer), t)
        st = {f["path"]: f["state"] for f in rep.get("files", [])}
        check("an absent file in a readable tree stays only_left (exit 1)", code == 1 and st.get("own/lib/lean/Lib/A.olean") == "only_left", f"exit {code}")

# 12-16. --build-paths: explain differences that come from the folder a build was made in, never more.
def olean(base: int, body: bytes) -> bytes:
    """A minimal .olean v2 part: magic, version, Lean version, githash, base address, root, then body."""
    head = b"olean" + bytes([2, 1]) + b"4.36.0".ljust(33, b"\0") + b"0" * 40
    assert len(head) == 80
    return head + base.to_bytes(8, "little") + (base + 96).to_bytes(8, "little") + body


def server(base: int, path: bytes) -> bytes:
    """A server part: a stored message holding the build path (padded to 8), then an object at a fixed place after it."""
    msg = (path + b"/Lib/A.lean").ljust(-(-len(path + b"/Lib/A.lean") // 8) * 8, b"\0")
    return olean(base, msg + bytes.fromhex("0000000018000200") + b"\x11" * 16)


def obj_addr(base: int, path: bytes) -> int:
    return base + 96 + (-(-len(path + b"/Lib/A.lean") // 8) * 8)


def private(base: int, ref: int, tail: bytes = b"\x22" * 8) -> bytes:
    return olean(base, bytes.fromhex("0000000020000201") + ref.to_bytes(8, "little") + tail)


LP, RP = b"/tmp/lvm", b"/tmp/lvm-arm64"   # 6 bytes longer: the message pads to 8 more bytes on the right
BS, BP = 0x3732F4480000, 0x3732F4490000


def pair(name: str, right_private: bytes | None = None, right_server: bytes | None = None, left_server: bytes | None = None):
    lf = dict(BASE); rf = dict(BASE)
    lf["own/lib/lean/Lib/A.olean.server"] = left_server or server(BS, LP)
    rf["own/lib/lean/Lib/A.olean.server"] = right_server or server(BS, RP)
    lf["own/lib/lean/Lib/A.olean.private"] = private(BP, obj_addr(BS, LP))
    rf["own/lib/lean/Lib/A.olean.private"] = right_private or private(BP, obj_addr(BS, RP))
    return make_build(t / f"l{name}", lf), make_build(t / f"r{name}", rf)


def run_bp(left: Path, right: Path, tmp: Path, paths=(LP, RP)) -> tuple[int, dict]:
    out = tmp / "report-bp.json"
    r = subprocess.run([sys.executable, str(TOOL), str(left), str(right), "--json", str(out), "--build-paths", paths[0].decode(), paths[1].decode()], capture_output=True, text=True)
    return r.returncode, (json.loads(out.read_text()) if out.exists() else {})


def expl(rep: dict) -> dict:
    return {f["path"].rsplit("/", 1)[-1]: f.get("explanation") for f in rep.get("files", []) if f["state"] == "differ"}


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    # 12. the real case: a server part holding each build path, and a private part that only points past it
    l, r = pair("12")
    code, rep = run_bp(l, r, t)
    check("build path: still DIFFERENT, exit 1 (an explanation never changes the verdict)", code == 1 and rep.get("verdict") == "DIFFERENT", f"exit {code}")
    check("build path: server part is build_path, private part is pointer_shift", expl(rep) == {"A.olean.server": "build_path", "A.olean.private": "pointer_shift"}, str(expl(rep)))
    check("build path: counts say 0 unexplained", rep.get("explained") == {"build_path": 1, "pointer_shift": 1, "unexplained": 0}, str(rep.get("explained")))
    # 13. without --build-paths nothing is explained (unchanged behaviour)
    code, rep = run(l, r, t)
    check("without --build-paths: no explanation fields", code == 1 and "explained" not in rep and all("explanation" not in f for f in rep.get("files", [])))
    # 14. the private part ALSO changes a byte that is not a pointer: unexplained
    lp = private(BP, obj_addr(BS, RP), b"\x23" + b"\x22" * 7)
    l, r = pair("14", right_private=lp)
    code, rep = run_bp(l, r, t)
    check("a non-pointer byte changed: the private part is unexplained", expl(rep).get("A.olean.private") == "unexplained", str(expl(rep)))
    # 15. the pointer lands on an object with a different header: unexplained
    bad = server(BS, RP).replace(bytes.fromhex("0000000018000200"), bytes.fromhex("0000000018000300"))
    l, r = pair("15", right_server=bad)
    code, rep = run_bp(l, r, t)
    check("pointer to a different object: the private part is unexplained", expl(rep).get("A.olean.private") == "unexplained", str(expl(rep)))
    # 16. the server part does not hold the given path (wrong --build-paths): nothing is explained
    code, rep = run_bp(*pair("16"), t, paths=(b"/tmp/other", b"/tmp/other-arm"))
    check("wrong build paths: both parts unexplained", set(expl(rep).values()) == {"unexplained"}, str(expl(rep)))

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("all checks passed")
