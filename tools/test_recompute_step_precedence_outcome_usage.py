#!/usr/bin/env python3
"""8263/precedence and eas/precedence outcome_timestamp range & exit-1 verdict contract (#95 / #96 follow-up).

Supported `outcome_timestamp` range for both recipes:
  `0 .. 18446744073709551615` (`uint64` Unix seconds, 1..20 ASCII decimal digits).

Why both layers matter (pipavlo82, #96 post-merge follow-up on 69c67d5):
  1. On Python 3.12+ with the default 4,300-digit integer string conversion limit, a 4,301-digit
     decimal matched `^[0-9]+$`, let both recipes start reading evidence, and then raised
     `ValueError` at `int(outcome)` — exiting 1 without a verdict marker on the CLI and reporting
     `verified-bad / deny` through the public MCP `recompute_step` tool.
  2. More generally, any `exit 1` without a single verifier rejection verdict line is a failure to
     run the check, never a refutation, across BOTH public interfaces (`bin/recompute-step` CLI and
     `mcp/server.py` `recompute_step`).

Controls (fully offline — stand-in `ots` and `cast` on PATH, local HTTP server for 8263 explorer
simulation on a disposable copy, closed localhost proxy otherwise, stdlib AST loader for
`mcp/server.py` so CI needs no `mcp` / `starlette` / `pycryptodome` install):
  1. Malformed and out-of-range `outcome_timestamp` inputs (including `2^64`, 21-digit, 4,301-digit
     `"9"*4301`, `"0"*4301`, negative, `-0`, `+42`, float, underscore, hex, whitespace, non-ASCII
     digits, trailing `""`) on BOTH recipes through BOTH public interfaces (CLI + MCP):
       - CLI exits 64 before any `ots`, `cast`, or HTTP work, prints `usage:` naming `0..2^64-1`,
         emits no `Traceback` and no verdict marker;
       - MCP `recompute_step` returns `verdict == "error"`, `gate == "error"`, never `verified-bad`.
  2. Supported boundary values (`0`, `1000`, `2000`, `2^64 - 1 = 18446744073709551615`, omitted,
     and `eas/precedence <uid> "" <rpc>`) reach the precedence comparison on BOTH recipes and BOTH
     public interfaces (`VERIFIED-GOOD` / `verified-good` vs genuine `VERIFIED-BAD` / `verified-bad`).
  3. Exit-1-without-verdict defense through BOTH public interfaces:
       - CLI: unexpected upstream output shapes (`cast` returning malformed tuple; explorer JSON
         missing `merkle_root`/`timestamp`) exit 2 (`⊘ UNVERIFIABLE`), never 1;
       - MCP: `recompute_step` called against an `exit 1` with no verdict line (e.g. a Python
         `ValueError` traceback, shell failure, repeated verdict lines, or conflicting verdict
         lines) returns `verdict == "unverifiable"` (`fail-closed (defer/deny)` / `annotate`),
         NEVER `verified-bad`.
  4. Load-bearing removal controls on disposable copies:
       - restoring the `69c67d5` unbounded regex + post-evidence `int(outcome)` reproduces the
         4,301-digit failure;
       - bypassing `_step_rc` in `mcp/server.py` reproduces the pre-fix `exit 1 -> verified-bad`
         misclassification on a verdictless crash.
"""
from __future__ import annotations

import ast
import copy
import http.server
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / "bin" / "recompute-step"
MCP_SERVER = ROOT / "mcp" / "server.py"

MAX_UINT64 = (1 << 64) - 1  # 18446744073709551615
GUARD = 'if not re.fullmatch(r"[0-9]{1,20}", outcome) or int(outcome) > MAX_OUTCOME_TS:'

DIGEST = "a42205d7e39c684f0aa43f80fe7ea1aa8e180df93ff46e82b5bff95b70c663e9"
MERKLE_ROOT = "0b7c456e" + "ab" * 28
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
    str(MAX_UINT64 + 1),   # 18446744073709551616 (2^64, 20 digits, 1 over max)
    "1" * 21,              # 21 digits
    "9" * 4301,            # exceeds Python 3.12 default 4,300-digit int() conversion limit
    "0" * 4301,            # 4,301 leading zeros (also > 4,300 chars)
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


def _load_mcp_surface(bin_dir: Path, env: dict[str, str]) -> dict[str, Any]:
    """Load the exact MCP helper + recompute_step functions from mcp/server.py using stdlib AST
    (CI does not install fastmcp / starlette / pycryptodome)."""
    src = MCP_SERVER.read_text(encoding="utf-8")
    mod = ast.parse(src, filename=str(MCP_SERVER))
    wanted_fns = {"_run", "_tail", "_verdict", "_step_compute_only", "_step_rc", "recompute_step"}
    wanted_assigns = {"_STEP_GOOD", "_STEP_BAD", "_STEP_UNV"}
    nodes: list[ast.stmt] = []
    for node in mod.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id in wanted_assigns for t in node.targets):
                nodes.append(copy.deepcopy(node))
        elif isinstance(node, ast.FunctionDef) and node.name in wanted_fns:
            fn = copy.deepcopy(node)
            fn.decorator_list = []
            nodes.append(fn)
    ns: dict[str, Any] = {
        "__builtins__": __builtins__,
        "os": os,
        "re": __import__("re"),
        "subprocess": subprocess,
        "Path": Path,
        "BIN": bin_dir,
        "ENV": env,
    }
    compiled = compile(ast.Module(body=nodes, type_ignores=[]), str(MCP_SERVER), "exec")
    exec(compiled, ns)
    return ns


class _BlockstreamHandler(http.server.BaseHTTPRequestHandler):
    block_payload: bytes = b""

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/block-height/"):
            body = b"00000000000000000001blockhash"
        elif self.path.startswith("/api/block/"):
            body = self.block_payload
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


class PrecedenceOutcomeUsageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        shutil.copy2(STEP, self.bin_dir / "recompute-step")

        self.ots_called = self.tmp / "ots.called"
        self.cast_called = self.tmp / "cast.called"
        self.rpc_seen = self.tmp / "cast.rpc"
        self.proof = self.tmp / "sample.ots"
        self.proof.write_bytes(b"\x00")

        self._set_ots_pending()
        self._set_cast_tuple(EAS_TUPLE)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def _set_ots_pending(self) -> None:
        _write_exec(
            self.tmp / "ots",
            f"#!/bin/sh\necho 1 > '{self.ots_called}'\n"
            "echo 'Pending confirmation in Bitcoin blockchain' >&2\nexit 1\n",
        )

    def _set_ots_anchored(self, root: str = MERKLE_ROOT) -> None:
        _write_exec(
            self.tmp / "ots",
            f"#!/bin/sh\necho 1 > '{self.ots_called}'\n"
            f"echo 'Success! Bitcoin block 955810 has merkleroot {root}' >&2\nexit 0\n",
        )

    def _set_cast_tuple(self, payload: str) -> None:
        _write_exec(
            self.tmp / "cast",
            f"#!/bin/sh\necho 1 > '{self.cast_called}'\n"
            f"printf '%s\\n' \"$*\" > '{self.rpc_seen}'\n"
            f"printf '%s\\n' '{payload}'\nexit 0\n",
        )

    def _env(self, *, block_proxy: bool = True) -> dict[str, str]:
        env = dict(os.environ, PATH=f"{self.tmp}:{os.environ.get('PATH', '')}")
        if block_proxy:
            env["HTTPS_PROXY"] = "http://127.0.0.1:1"
            env["HTTP_PROXY"] = "http://127.0.0.1:1"
        else:
            env.pop("HTTPS_PROXY", None)
            env.pop("HTTP_PROXY", None)
            env["NO_PROXY"] = "127.0.0.1,localhost"
        return env

    def _reset_canaries(self) -> None:
        self.ots_called.unlink(missing_ok=True)
        self.cast_called.unlink(missing_ok=True)
        self.rpc_seen.unlink(missing_ok=True)

    def _run_cli(
        self, *args: str, step_bin: Path | None = None, block_proxy: bool = True
    ) -> subprocess.CompletedProcess[str]:
        self._reset_canaries()
        target = step_bin or (self.bin_dir / "recompute-step")
        return subprocess.run(
            ["bash", str(target), *args],
            capture_output=True,
            text=True,
            env=self._env(block_proxy=block_proxy),
            timeout=30,
        )

    def _run_mcp(
        self,
        recipe: str,
        args: list[str],
        *,
        reversible: bool = False,
        bin_dir: Path | None = None,
        block_proxy: bool = True,
    ) -> dict[str, Any]:
        self._reset_canaries()
        ns = _load_mcp_surface(bin_dir or self.bin_dir, self._env(block_proxy=block_proxy))
        res: dict[str, Any] = ns["recompute_step"](recipe=recipe, args=args, reversible=reversible)
        return res

    def _assert_cli_usage_rejected(
        self, proc: subprocess.CompletedProcess[str], canary: Path, label: str
    ) -> None:
        combined = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 64, f"{label}: want rc=64, got {proc.returncode}:\n{combined}")
        self.assertFalse(canary.exists(), f"{label}: external tool ran before outcome validation")
        self.assertIn("usage:", proc.stderr, f"{label}: missing usage diagnostic on stderr")
        self.assertIn(str(MAX_UINT64), proc.stderr, f"{label}: usage did not state supported range")
        self.assertNotIn("Traceback", combined, f"{label}: leaked Python traceback")
        for marker in ("VERIFIED-BAD", "VERIFIED-GOOD", "UNVERIFIABLE"):
            self.assertNotIn(marker, combined, f"{label}: bad usage emitted verdict marker {marker}")

    def test_1_bad_and_out_of_range_outcomes_rejected_across_cli_and_mcp(self) -> None:
        for bad in BAD_OUTCOMES:
            with self.subTest(recipe="8263/precedence", outcome=bad[:24]):
                p = self._run_cli("8263/precedence", DIGEST, "http://127.0.0.1:1/never-fetched.ots", bad)
                self._assert_cli_usage_rejected(p, self.ots_called, f"CLI 8263 {bad[:24]!r}")

                m = self._run_mcp("8263/precedence", [DIGEST, "http://127.0.0.1:1/never-fetched.ots", bad])
                self.assertEqual((m["verdict"], m["pass"], m["gate"]), ("error", False, "error"), m)
                self.assertFalse(self.ots_called.exists())

            with self.subTest(recipe="eas/precedence", outcome=bad[:24]):
                p = self._run_cli("eas/precedence", UID, bad)
                self._assert_cli_usage_rejected(p, self.cast_called, f"CLI eas {bad[:24]!r}")

                m = self._run_mcp("eas/precedence", [UID, bad])
                self.assertEqual((m["verdict"], m["pass"], m["gate"]), ("error", False, "error"), m)
                self.assertFalse(self.cast_called.exists())

    def test_2_supported_range_boundaries_work_across_cli_and_mcp(self) -> None:
        # eas/precedence with anchor_time = 1000:
        #   omitted, ""+<rpc>, "2000", and "2^64-1" -> VERIFIED-GOOD / verified-good
        #   "1000" (same block) and "0" (< 1000)    -> VERIFIED-BAD  / verified-bad
        for args, want_rc, want_verdict in (
            ([UID], 0, "verified-good"),
            ([UID, "", "http://127.0.0.1:8545"], 0, "verified-good"),
            ([UID, "2000"], 0, "verified-good"),
            ([UID, str(MAX_UINT64)], 0, "verified-good"),
            ([UID, "1000"], 1, "verified-bad"),
            ([UID, "0"], 1, "verified-bad"),
        ):
            p = self._run_cli("eas/precedence", *args)
            self.assertEqual(p.returncode, want_rc, p.stdout + p.stderr)
            self.assertTrue(self.cast_called.exists())

            m = self._run_mcp("eas/precedence", args)
            self.assertEqual(m["verdict"], want_verdict, m)
            self.assertEqual(m["pass"], want_rc == 0)

        # 8263/precedence against a local HTTP stand-in explorer on a disposable copy:
        #   outcome = 2^64-1 -> VERIFIED-GOOD / verified-good
        #   outcome = 1000   -> VERIFIED-BAD  / verified-bad (same block_time = 1000)
        #   outcome = 0      -> VERIFIED-BAD  / verified-bad
        self._set_ots_anchored()
        _BlockstreamHandler.block_payload = json.dumps(
            {"merkle_root": MERKLE_ROOT, "timestamp": 1000}
        ).encode("utf-8")
        srv = http.server.HTTPServer(("127.0.0.1", 0), _BlockstreamHandler)
        port = srv.server_port
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            local_bin = self.tmp / "bin_local_explorer"
            local_bin.mkdir()
            patched = STEP.read_text(encoding="utf-8").replace(
                "https://blockstream.info/api", f"http://127.0.0.1:{port}/api"
            )
            _write_exec(local_bin / "recompute-step", patched)

            for outcome_arg, want_rc, want_verdict in (
                (str(MAX_UINT64), 0, "verified-good"),
                ("1000", 1, "verified-bad"),
                ("0", 1, "verified-bad"),
            ):
                p = self._run_cli(
                    "8263/precedence", DIGEST, str(self.proof), outcome_arg,
                    step_bin=local_bin / "recompute-step", block_proxy=False,
                )
                self.assertEqual(p.returncode, want_rc, p.stdout + p.stderr)
                m = self._run_mcp(
                    "8263/precedence", [DIGEST, str(self.proof), outcome_arg],
                    bin_dir=local_bin, block_proxy=False,
                )
                self.assertEqual(m["verdict"], want_verdict, m)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_3_exit_1_without_verifier_verdict_cannot_become_verified_bad(self) -> None:
        # A. CLI interface: malformed dependency payloads after the call must exit 2 (UNVERIFIABLE),
        #    never exit 1 with a traceback.
        self._set_cast_tuple("(0x00)")  # fewer than 8 fields -> previously IndexError exit 1
        p_eas = self._run_cli("eas/precedence", UID, "2000")
        self.assertEqual(p_eas.returncode, 2, p_eas.stdout + p_eas.stderr)
        self.assertIn("UNVERIFIABLE", p_eas.stdout)
        self.assertNotIn("VERIFIED-BAD", p_eas.stdout + p_eas.stderr)
        m_eas = self._run_mcp("eas/precedence", [UID, "2000"])
        self.assertEqual(m_eas["verdict"], "unverifiable", m_eas)

        # 8263/precedence with explorer returning {} (missing merkle_root/timestamp) -> exit 2, never 1
        self._set_ots_anchored()
        _BlockstreamHandler.block_payload = b"{}"
        srv = http.server.HTTPServer(("127.0.0.1", 0), _BlockstreamHandler)
        port = srv.server_port
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            local_bin = self.tmp / "bin_bad_explorer"
            local_bin.mkdir()
            patched = STEP.read_text(encoding="utf-8").replace(
                "https://blockstream.info/api", f"http://127.0.0.1:{port}/api"
            )
            _write_exec(local_bin / "recompute-step", patched)
            p_ots = self._run_cli(
                "8263/precedence", DIGEST, str(self.proof), "2000",
                step_bin=local_bin / "recompute-step", block_proxy=False,
            )
            self.assertEqual(p_ots.returncode, 2, p_ots.stdout + p_ots.stderr)
            self.assertIn("UNVERIFIABLE", p_ots.stdout)
            m_ots = self._run_mcp(
                "8263/precedence", [DIGEST, str(self.proof), "2000"],
                bin_dir=local_bin, block_proxy=False,
            )
            self.assertEqual(m_ots["verdict"], "unverifiable", m_ots)
        finally:
            srv.shutdown()
            srv.server_close()

        # B. Public MCP interface: even if `bin/recompute-step` itself exits 1 WITHOUT a verifier
        #    verdict marker (simulated Python ValueError traceback, empty crash, repeated/conflicting
        #    verdict lines), `recompute_step` MUST report `unverifiable`, NEVER `verified-bad`.
        crash_bin = self.tmp / "bin_crash"
        crash_bin.mkdir()
        _write_exec(
            crash_bin / "recompute-step",
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "print('→ 8263/precedence: started reading evidence...')\n"
            "raise ValueError('Exceeds the limit (4300 digits) for integer string conversion')\n",
        )
        for recipe, args in (
            ("8263/precedence", [DIGEST, str(self.proof), "9" * 4301]),
            ("eas/precedence", [UID, "9" * 4301]),
        ):
            res_strict = self._run_mcp(recipe, args, bin_dir=crash_bin)
            self.assertEqual(
                (res_strict["verdict"], res_strict["pass"], res_strict["gate"]),
                ("unverifiable", False, "fail-closed (defer/deny)"),
                res_strict,
            )
            res_rev = self._run_mcp(recipe, args, reversible=True, bin_dir=crash_bin)
            self.assertEqual(
                (res_rev["verdict"], res_rev["pass"], res_rev["gate"]),
                ("unverifiable", False, "annotate"),
                res_rev,
            )

        # Direct unit table on _step_rc (ambiguous / repeated / missing / compute-only / genuine):
        ns = _load_mcp_surface(self.bin_dir, self._env())
        step_rc = ns["_step_rc"]
        assert callable(step_rc)
        for label, rc, out, recipe, rargs, want in (
            ("genuine VERIFIED-BAD", 1, "✗ VERIFIED-BAD — anchor not strictly before", "8263/precedence", [DIGEST, "p", "10"], 1),
            ("genuine MISMATCH", 1, "✗ MISMATCH — recomputed ≠ expected", "wyriwe/raw", ["0x00", "0x01"], 1),
            ("exit 1 from traceback (no verdict)", 1, "→ eas/precedence\n", "eas/precedence", [UID, "9" * 4301], 2),
            ("exit 1 mentioning VERIFIED-BAD mid-line", 1, "note: VERIFIED-BAD means x\n", "eas/precedence", [UID], 2),
            ("exit 1 with repeated VERIFIED-BAD", 1, "✗ VERIFIED-BAD — a\n✗ VERIFIED-BAD — b", "eas/precedence", [UID], 2),
            ("exit 1 with GOOD + BAD", 1, "✓ VERIFIED-GOOD — a\n✗ VERIFIED-BAD — b", "eas/precedence", [UID], 2),
            ("exit 0 with VERIFIED-GOOD", 0, "✓ VERIFIED-GOOD — ok", "eas/precedence", [UID], 0),
            ("exit 0 without verdict on precedence", 0, "→ eas/precedence\n", "eas/precedence", [UID], 2),
            ("exit 0 compute-only 8004/agent-id", 0, "agentId: 0x00", "8004/agent-id", ["860"], 0),
            ("exit 64 usage stays 64", 64, "", "8263/precedence", [DIGEST, "p", "bad"], 64),
            ("exit 64 with stray verdict becomes 2", 64, "✗ VERIFIED-BAD — stray", "8263/precedence", [DIGEST, "p", "bad"], 2),
            ("timeout None becomes 2", None, "", "8263/precedence", [DIGEST, "p"], 2),
        ):
            with self.subTest(case=label):
                self.assertEqual(step_rc(rc, out, recipe, rargs), want)

    def test_4_both_guards_are_load_bearing(self) -> None:
        self._set_ots_pending()
        self._set_cast_tuple(EAS_TUPLE)

        # 1. Removing the 1..20-digit uint64 guard + post-entry int(outcome) reproduces the 4,301-digit bug:
        src = STEP.read_text(encoding="utf-8")
        self.assertEqual(src.count(GUARD), 2, "expected exact range guard in both precedence recipes")
        sabotaged_dir = self.tmp / "bin_sabotaged"
        sabotaged_dir.mkdir()
        sabotaged_src = (
            src.replace(GUARD, 'if not re.fullmatch(r"[0-9]+", outcome):')
            .replace("    outcome_ts = int(outcome)", "    outcome_ts = 1")
            .replace("strict = anchor_time < outcome_ts", "strict = anchor_time < int(outcome)")
            .replace("except BaseException as e:\n    unverifiable", "except () as e:\n    unverifiable")
        )
        _write_exec(sabotaged_dir / "recompute-step", sabotaged_src)

        # On Python with 4,300-digit int_max_str_digits, 4,301 digits crashes after calling `cast`!
        env = self._env()
        env["PYTHONINTMAXSTRDIGITS"] = "4300"
        p = subprocess.run(
            ["bash", str(sabotaged_dir / "recompute-step"), "eas/precedence", UID, "9" * 4301],
            capture_output=True, text=True, env=env, timeout=30,
        )
        self.assertEqual(p.returncode, 1)
        self.assertTrue(self.cast_called.exists())
        self.assertIn("ValueError", p.stderr)

        # Still: through the fixed MCP wrapper, even that sabotaged CLI exit 1 CANNOT become verified-bad!
        m_guarded = self._run_mcp("eas/precedence", [UID, "9" * 4301], bin_dir=sabotaged_dir)
        self.assertEqual(m_guarded["verdict"], "unverifiable", m_guarded)

        # 2. And if `_step_rc` in mcp/server.py is bypassed, that crash DOES misclassify as verified-bad:
        ns = _load_mcp_surface(sabotaged_dir, env)
        ns["_step_rc"] = lambda rc, out, recipe="", args=(): rc  # bypass _step_rc
        fn = ns["recompute_step"]
        assert callable(fn)
        m_unguarded = fn(recipe="eas/precedence", args=[UID, "9" * 4301], reversible=False)
        self.assertEqual((m_unguarded["verdict"], m_unguarded["gate"]), ("verified-bad", "deny"))


if __name__ == "__main__":
    unittest.main()
