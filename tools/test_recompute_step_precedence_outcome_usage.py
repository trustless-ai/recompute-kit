#!/usr/bin/env python3
"""8263/precedence and eas/precedence must reject malformed outcome timestamps with exit 64 (#95).

Before the fix both recipes parsed `int(outcome)` only after running their anchor/RPC checks. A
non-numeric `outcome_timestamp` raised `ValueError` and exited 1 with a traceback. Under the kit's
tri-state convention exit 1 means VERIFIED-BAD (`mcp/server.py` maps 1 -> "verified-bad" / gate
"deny"), so a bad CLI argument read as a refuted claim.

Controls (fully offline — stand-in `ots` and `cast` on PATH, closed localhost proxy so no network
call can succeed or hang):
  1. Invalid `outcome_timestamp` shapes (alpha, negative, `-0`, leading `+`, float, underscore,
     hex, surrounding/only whitespace, non-ASCII digits, trailing empty `""`) on BOTH recipes:
       - exit 64 (usage), never 1 / 2 / 0;
       - usage message on stderr, no `Traceback`, no verdict marker;
       - `ots` / `cast` canary NOT invoked (validated before any tool or network work).
  2. Valid inputs still reach their real paths:
       - `8263/precedence` with omitted outcome or valid decimal outcome ("0", "1790000000") passes
         validation, invokes `ots`, and returns exit 2 (`UNVERIFIABLE`) on a pending stub proof;
       - `eas/precedence` with stub `cast` (`time = 1000`):
           * omitted outcome               -> exit 0 (`VERIFIED-GOOD`)
           * `""` + explicit `<rpc>` arg   -> exit 0 (`VERIFIED-GOOD`, custom RPC still reachable)
           * outcome `"2000"` (> 1000)     -> exit 0 (`VERIFIED-GOOD`)
           * outcome `"1000"` (same block) -> exit 1 (`VERIFIED-BAD`)
           * outcome `"0"`    (< 1000)     -> exit 1 (`VERIFIED-BAD`, `0` is not skipped as falsy)
  3. Removal control on a disposable copy of `bin/recompute-step`: disabling the guard restores the
     pre-fix `ots` invocation on `8263/precedence` and the pre-fix exit 1 + `ValueError` traceback
     on `eas/precedence`.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / "bin" / "recompute-step"
GUARD = 'if has_outcome and not re.fullmatch(r"[0-9]+", outcome):'

DIGEST = "a42205d7e39c684f0aa43f80fe7ea1aa8e180df93ff46e82b5bff95b70c663e9"
UID = "0x" + "11" * 32

BAD_OUTCOMES = (
    "not-a-timestamp",
    "https://mainnet.base.org",
    "-1",
    "-0",
    "+42",
    "1790000000.5",
    "1_790_000_000",
    "0x6ab0aad0",
    " 1790000000",
    "1790000000 ",
    "   ",
    "١٢٣٤٥",
    "",
)

EAS_TUPLE = (
    "("
    + UID + ", "
    + "0x" + "22" * 32 + ", "
    + "1000, "
    + "0, "
    + "false, "
    + "0x" + "00" * 32 + ", "
    + "0x0000000000000000000000000000000000000001, "
    + "0x0000000000000000000000000000000000000002, "
    + "true, "
    + "0x"
    + ")"
)


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class PrecedenceOutcomeUsageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.ots_called = self.tmp / "ots.called"
        self.cast_called = self.tmp / "cast.called"
        self.rpc_seen = self.tmp / "cast.rpc"
        self.proof = self.tmp / "sample.ots"
        self.proof.write_bytes(b"\x00")

        _write_exec(
            self.tmp / "ots",
            f"#!/bin/sh\necho 1 > '{self.ots_called}'\n"
            "echo 'Pending confirmation in Bitcoin blockchain' >&2\nexit 1\n",
        )
        _write_exec(
            self.tmp / "cast",
            f"#!/bin/sh\necho 1 > '{self.cast_called}'\n"
            f"printf '%s\\n' \"$*\" > '{self.rpc_seen}'\n"
            f"printf '%s\\n' '{EAS_TUPLE}'\nexit 0\n",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def _run(self, *args: str, step_bin: Path = STEP) -> subprocess.CompletedProcess[str]:
        self.ots_called.unlink(missing_ok=True)
        self.cast_called.unlink(missing_ok=True)
        self.rpc_seen.unlink(missing_ok=True)
        env = dict(
            os.environ,
            PATH=f"{self.tmp}:{os.environ.get('PATH', '')}",
            HTTPS_PROXY="http://127.0.0.1:1",
            HTTP_PROXY="http://127.0.0.1:1",
        )
        return subprocess.run(
            ["bash", str(step_bin), *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    def _assert_usage_rejected(
        self, proc: subprocess.CompletedProcess[str], canary: Path, label: str
    ) -> None:
        combined = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 64, f"{label}: want rc=64, got {proc.returncode}:\n{combined}")
        self.assertFalse(canary.exists(), f"{label}: external tool ran before outcome validation")
        self.assertIn("usage:", proc.stderr, f"{label}: missing usage diagnostic on stderr")
        self.assertNotIn("Traceback", combined, f"{label}: leaked Python traceback")
        for marker in ("VERIFIED-BAD", "VERIFIED-GOOD", "UNVERIFIABLE"):
            self.assertNotIn(marker, combined, f"{label}: bad usage emitted verdict marker {marker}")

    def test_1_8263_precedence_rejects_bad_outcomes_before_work(self) -> None:
        for bad in BAD_OUTCOMES:
            with self.subTest(outcome=bad):
                # Pass an http:// proof URL too: if validation ran late, urlretrieve would fail with
                # UNVERIFIABLE (2) before ots even ran. Exit 64 proves the check is first.
                p = self._run("8263/precedence", DIGEST, "http://127.0.0.1:1/never-fetched.ots", bad)
                self._assert_usage_rejected(p, self.ots_called, f"8263/precedence {bad!r}")

    def test_2_eas_precedence_rejects_bad_outcomes_before_work(self) -> None:
        for bad in BAD_OUTCOMES:
            with self.subTest(outcome=bad):
                p = self._run("eas/precedence", UID, bad)
                self._assert_usage_rejected(p, self.cast_called, f"eas/precedence {bad!r}")

    def test_3_valid_and_omitted_outcomes_reach_recipe_logic(self) -> None:
        # 8263/precedence: omitted and valid decimal outcomes pass validation and invoke `ots`.
        for args in (
            ("8263/precedence", DIGEST, str(self.proof)),
            ("8263/precedence", DIGEST, str(self.proof), "0"),
            ("8263/precedence", DIGEST, str(self.proof), "1790000000"),
        ):
            p = self._run(*args)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertTrue(self.ots_called.exists())
            self.assertIn("UNVERIFIABLE", p.stdout)

        # eas/precedence: omitted outcome -> VERIFIED-GOOD (0)
        p = self._run("eas/precedence", UID)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(self.cast_called.exists())
        self.assertIn("VERIFIED-GOOD", p.stdout)

        # eas/precedence: empty outcome with explicit 4th <rpc> arg still forwards custom RPC
        p = self._run("eas/precedence", UID, "", "http://127.0.0.1:8545")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("http://127.0.0.1:8545", self.rpc_seen.read_text(encoding="utf-8"))

        # eas/precedence: anchor_time=1000 < outcome=2000 -> VERIFIED-GOOD (0)
        p = self._run("eas/precedence", UID, "2000")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("VERIFIED-GOOD", p.stdout)

        # eas/precedence: anchor_time=1000 < outcome=1000 is False -> VERIFIED-BAD (1)
        p = self._run("eas/precedence", UID, "1000")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("VERIFIED-BAD", p.stdout)

        # eas/precedence: outcome="0" is evaluated (not skipped as falsy) -> VERIFIED-BAD (1)
        p = self._run("eas/precedence", UID, "0")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("strict precedence:   1000 < 0", p.stdout)
        self.assertIn("VERIFIED-BAD", p.stdout)

    def test_4_guards_are_load_bearing(self) -> None:
        src = STEP.read_text(encoding="utf-8")
        self.assertEqual(src.count(GUARD), 2, "expected exact guard in both precedence recipes")
        sabotaged = self.tmp / "recompute-step-sabotaged"
        _write_exec(sabotaged, src.replace(GUARD, "if False:"))

        # Without the guard, 8263/precedence invokes `ots` even when given a non-numeric outcome.
        p8263 = self._run("8263/precedence", DIGEST, str(self.proof), "not-a-timestamp", step_bin=sabotaged)
        self.assertNotEqual(p8263.returncode, 64)
        self.assertTrue(self.ots_called.exists())

        # Without the guard, eas/precedence runs cast and crashes at int(outcome) with exit 1 + ValueError.
        peas = self._run("eas/precedence", UID, "not-a-timestamp", step_bin=sabotaged)
        self.assertEqual(peas.returncode, 1)
        self.assertTrue(self.cast_called.exists())
        self.assertIn("ValueError", peas.stderr)


if __name__ == "__main__":
    unittest.main()
