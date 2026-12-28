#!/usr/bin/env python3
"""Checker for lean-replay-record.v0: verifies a Lean proof-replay record without rerunning any proof.

It checks the record's shape, that its counts add up, that its verdict follows from its fields, and computes its id:
the SHA-256 of the record encoded by encode-json-utf8-lf.v0 (this kit's canonical JSON). Usage:
  checker.py RECORD.json            -> one JSON line: {"status":"valid","record_id":...} or {"status":"invalid","reason":...}
A `fault` argument (used by the gate's negative controls only) disables one rule.
"""
from __future__ import annotations
import hashlib, importlib.util, json, pathlib, re, sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("lean_replay_record_enc", HERE.parent / "encode-json-utf8-lf-v0" / "encoder.py")
enc = importlib.util.module_from_spec(_spec); sys.modules["lean_replay_record_enc"] = enc
_spec.loader.exec_module(enc)

HEX40, HEX64 = re.compile(r"^[0-9a-f]{40}$"), re.compile(r"^[0-9a-f]{64}$")
REQUIRED = {  # path -> type
    "schema": str, "subject.repo": str, "subject.commit": str, "toolchain.lean": str, "toolchain.lean_commit": str,
    "toolchain.lake": str, "dependencies": list, "dependencies_on_pin": bool, "built_from": str, "build.command": str,
    "build.exit": int, "build.jobs": int, "build.log_sha256": str, "negative_control.fixture": str,
    "negative_control.fixture_sha256": str, "negative_control.rejected": bool, "replay.tool": str, "replay.script": str,
    "replay.script_sha256": str, "replay.parallel": int, "replay.budget_seconds": int, "replay.modules": int,
    "replay.skipped_declare_nothing": int, "replay.targets": int, "replay.replayed": int, "replay.failed": int,
    "replay.over_budget": int, "replay.log_sha256": str, "checkout_clean_after": bool, "verdict": str,
    "platform": dict, "run.date": str, "run.scheduler_job": str, "run.where": str, "notes": str}


class Invalid(Exception):
    pass


def _get(rec: dict, path: str) -> Any:
    v: Any = rec
    for part in path.split("."):
        if not isinstance(v, dict) or part not in v:
            raise Invalid("MISSING_FIELD")
        v = v[part]
    return v


def _to_abstract(v: Any) -> Any:
    """Plain JSON value -> the encoder's abstract values. Floats are refused: a record holds no binary floats."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, int):
        return enc.IntegerValue(v)
    if isinstance(v, float):
        raise Invalid("FLOAT_NOT_ALLOWED")
    if isinstance(v, list):
        return [_to_abstract(x) for x in v]
    if isinstance(v, dict):
        return enc.ObjectValue(tuple((k, _to_abstract(x)) for k, x in v.items()))
    raise Invalid("BAD_TYPE")


def expected_verdict(rec: dict) -> str:
    r = rec["replay"]
    if (not rec["dependencies_on_pin"] or rec["build"]["exit"] != 0 or not rec["negative_control"]["rejected"]
            or r["failed"] > 0):
        return "FAIL"
    if r["over_budget"] > 0 or r["replayed"] < r["targets"] or r["targets"] == 0:
        return "NOT RUN"
    return "PASS"


def check(rec: Any, fault: str | None = None) -> dict:
    try:
        if not isinstance(rec, dict):
            raise Invalid("BAD_TYPE")
        for path, typ in REQUIRED.items():
            v = _get(rec, path)
            if typ is int and (isinstance(v, bool) or not isinstance(v, int)):
                raise Invalid("FLOAT_NOT_ALLOWED" if isinstance(v, float) else "BAD_TYPE")
            if typ is not int and not isinstance(v, typ):
                raise Invalid("BAD_TYPE")
        if rec["schema"] != "lean-replay-record.v0":
            raise Invalid("UNKNOWN_SCHEMA")
        if fault != "skip_hex_check":
            if not HEX40.match(rec["subject"]["commit"]) or not HEX40.match(rec["toolchain"]["lean_commit"]):
                raise Invalid("BAD_COMMIT")
            for path in ("build.log_sha256", "negative_control.fixture_sha256", "replay.script_sha256", "replay.log_sha256"):
                if not HEX64.match(_get(rec, path)):
                    raise Invalid("BAD_DIGEST")
        bf = rec["built_from"]
        if not (bf == "source" or (bf.startswith("cache ") and HEX64.match(bf[6:]))):
            raise Invalid("BAD_BUILT_FROM")
        r = rec["replay"]
        if any(r[k] < 0 for k in ("modules", "skipped_declare_nothing", "targets", "replayed", "failed", "over_budget")):
            raise Invalid("COUNT_MISMATCH")
        if fault != "skip_count_check":
            # A stopped run can leave targets unattempted (NOT RUN), so the three counts may sum to less, never more.
            if r["replayed"] + r["failed"] + r["over_budget"] > r["targets"]:
                raise Invalid("COUNT_MISMATCH")
            if r["modules"] != r["targets"] + r["skipped_declare_nothing"]:
                raise Invalid("COUNT_MISMATCH")
        if rec["verdict"] not in ("PASS", "FAIL", "NOT RUN"):
            raise Invalid("UNKNOWN_VERDICT")
        if fault != "skip_verdict_check" and rec["verdict"] != expected_verdict(rec):
            raise Invalid("VERDICT_MISMATCH")
        body = enc.encode(_to_abstract(rec), "codepoint_sort" if fault == "codepoint_sort" else None)
        return {"status": "valid", "record_id": hashlib.sha256(body).hexdigest()}
    except Invalid as e:
        return {"status": "invalid", "reason": str(e)}
    except enc.DomainError as e:
        return {"status": "invalid", "reason": "ENCODING_" + e.category}


if __name__ == "__main__":
    print(json.dumps(check(json.load(open(sys.argv[1]))), sort_keys=True))
