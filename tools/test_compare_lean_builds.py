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

if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("all checks passed")
