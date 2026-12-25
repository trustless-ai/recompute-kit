#!/usr/bin/env python3
"""Gate for lean-replay-record.v0.

`gate.py --grade`: the checker must reproduce every vector (status, reason and record id), and each negative control
(a checker with one rule disabled) must fail at least one gradeable vector. Grading bookkeeping is the kit's shared
`conformance/_self_grading.py`: a missing or malformed expectation is ungradable (exit 2), a real mismatch is refuted
(exit 1) and takes precedence, and an empty corpus is UNVERIFIABLE: ZERO_CASES (exit 2).
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import runpy
import sys

HERE = pathlib.Path(__file__).resolve().parent
sp = importlib.util.spec_from_file_location("lrr_checker", HERE / "checker.py")
chk = importlib.util.module_from_spec(sp)
sys.modules["lrr_checker"] = chk
sp.loader.exec_module(chk)
Grading = runpy.run_path(str(HERE.parent / "_self_grading.py"))["Grading"]
NEGATIVE_CONTROLS = ("skip_verdict_check", "skip_count_check", "skip_hex_check", "codepoint_sort")
SHAPE = {"required": ("status",), "types": {"status": "string", "reason": "string", "record_id": "string"}}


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


def outcome(v: dict, fault: str | None = None) -> bool:
    want, got = v["expect"], chk.check(v["record"], fault)
    return (got.get("status"), got.get("reason"), got.get("record_id")) == (
        want.get("status"), want.get("reason"), want.get("record_id"))


def main() -> int:
    vectors = load()
    if len(vectors) == 0:
        print("UNVERIFIABLE: ZERO_CASES (the corpus admits no vector; zero cases certify nothing)", file=sys.stderr)
        return 2
    grading = Grading(vectors)
    gradeable = []
    for i, v in enumerate(vectors):
        if not isinstance(v, dict) or "record" not in v:
            grading.ungradable(i, "missing record")
            continue
        if not grading.expectation(i, v, "expect", **SHAPE):
            continue
        reproduced = outcome(v)
        if not reproduced:
            print(f"BAD {grading.names[i]}: differs from normative expectation")
        grading.record(i, reproduced)
        gradeable.append(v)
    print(f"{grading.reproduced}/{grading.admitted} vectors reproduced")
    code = grading.finish()
    if code == 0 and gradeable:
        for fault in NEGATIVE_CONTROLS:
            caught = [v["id"] for v in gradeable if not outcome(v, fault)]
            print(f"negative control {fault}: {'caught by ' + ', '.join(caught[:3]) if caught else 'NOT CAUGHT'}")
            if not caught:
                code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
