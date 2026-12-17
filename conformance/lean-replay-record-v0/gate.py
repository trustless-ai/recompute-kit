#!/usr/bin/env python3
"""Gate for lean-replay-record.v0.

`gate.py --grade`: the checker must reproduce every vector (status, reason and record id), and each negative control
(a checker with one rule disabled) must fail at least one vector. Exit 0 only when both hold; 1 on any mismatch or
ungradeable case; 2 (UNVERIFIABLE: ZERO_CASES) when the corpus admits no vector.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sp = importlib.util.spec_from_file_location("lrr_checker", HERE / "checker.py")
chk = importlib.util.module_from_spec(sp)
sys.modules["lrr_checker"] = chk
sp.loader.exec_module(chk)
NEGATIVE_CONTROLS = ("skip_verdict_check", "skip_count_check", "skip_hex_check", "codepoint_sort")


def load() -> list:
    try:
        doc = json.loads((HERE / "lean-replay-record-v0.vectors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"SUITE: cannot read the vectors: {e}", file=sys.stderr)
        sys.exit(1)
    vectors = doc.get("vectors") if isinstance(doc, dict) else None
    if not isinstance(vectors, list):
        print("SUITE: `vectors` is not a list", file=sys.stderr)
        sys.exit(1)
    return vectors


def grade(vectors: list, fault: str | None = None) -> list[str]:
    """-> the ids of the vectors NOT reproduced. A vector with no expectation cannot be graded, so it counts as not
    reproduced: a corpus of N+1 with one ungradeable case is never N+1/N+1."""
    bad = []
    for v in vectors:
        want = v.get("expect") if isinstance(v, dict) else None
        vid = v.get("id", "?") if isinstance(v, dict) else "?"
        if not isinstance(want, dict) or "record" not in v:
            bad.append(vid)
            continue
        got = chk.check(v["record"], fault)
        if (got.get("status"), got.get("reason"), got.get("record_id")) != (
                want.get("status"), want.get("reason"), want.get("record_id")):
            bad.append(vid)
    return bad


def main() -> int:
    vectors = load()
    if len(vectors) == 0:
        print("UNVERIFIABLE: ZERO_CASES (the corpus admits no vector; zero cases certify nothing)", file=sys.stderr)
        return 2
    failures = grade(vectors)
    for vid in failures:
        print(f"FAIL {vid}")
    print(f"{len(vectors) - len(failures)}/{len(vectors)} vectors reproduced")
    ok = not failures
    if vectors:
        for fault in NEGATIVE_CONTROLS:
            caught = grade(vectors, fault)
            print(f"negative control {fault}: {'caught by ' + ', '.join(caught[:3]) if caught else 'NOT CAUGHT'}")
            ok = ok and bool(caught)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
