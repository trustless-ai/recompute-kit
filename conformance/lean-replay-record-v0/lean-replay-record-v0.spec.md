# lean-replay-record.v0

A record of one Lean proof replay: a library built from source at a commit, then Lean's independent checker
(`leanchecker`) re-accepting its modules, with a negative control first. This contract says when such a record is
well formed, when its verdict is right, and what its id is. It checks a record; it does not rerun the proofs.

## Fields

As `checker.py`'s `REQUIRED` lists them, every one present with its type. Integers only: a record holds no binary
floating-point number (`FLOAT_NOT_ALLOWED`).

## Rules

- **R1 schema.** `schema` is `lean-replay-record.v0` (`UNKNOWN_SCHEMA`).
- **R2 pins.** `subject.commit` and `toolchain.lean_commit` are 40 lowercase hex digits (`BAD_COMMIT`); every
  `*_sha256` field is 64 (`BAD_DIGEST`).
- **R3 provenance.** `built_from` is `source`, or `cache <64 hex>`, the SHA-256 of the cached build used
  (`BAD_BUILT_FROM`). A cached build only shows that the kernel accepts those files, not that they match the source.
- **R4 counts.** `modules = targets + skipped_declare_nothing`, and `replayed + failed + over_budget ≤ targets`: a
  stopped run can leave targets unattempted, never count more (`COUNT_MISMATCH`).
- **R5 verdict.** `FAIL` when a dependency is off its pin, the build failed, the negative control was accepted, or any
  module failed. Otherwise `NOT RUN` when a module was over budget, a target was not replayed, or there were no
  targets. Otherwise `PASS`. A record whose `verdict` differs is invalid (`VERDICT_MISMATCH`). FAIL takes precedence:
  over budget is not a failure of a proof and never a pass.
- **R6 id.** The record's id is the SHA-256 of the record encoded by `encode-json-utf8-lf.v0` (this kit's canonical
  JSON: keys sorted by UTF-16 code units, no whitespace, a terminal LF).

## Vectors

`lean-replay-record-v0.vectors.json`: two real records, EthLib `c4474ed4` (job 2357483) and lean-sphincs `d06a1ad1`
`formal/` (jobs 2358372 + 2358467), and records derived from the EthLib one, 8
valid (the two real PASS records, NOT RUN twice, FAIL twice, a cached build, a key-order case) and 13 invalid, each with its expected reason.
`gate.py --grade` requires every vector and four negative controls (a checker that skips R5, R4, R2, or sorts keys by
code point) each caught by at least one vector.

## Credit

The base vector is the record of a real run on Deucalion. Compute for this work was provided on Deucalion (CNCA/FCCN) under project 2026.00071.INOVIA.VERTICECRIATIVO, awarded by FCT through the BSC AI Factory.
