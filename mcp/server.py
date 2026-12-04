#!/usr/bin/env python3
"""recompute-kit MCP server — the recompute-don't-trust verbs as MCP tools.

Wraps bin/recompute-repo, bin/verify-claim, bin/recheck-ci and returns COMPACT
structured results ({pass, ref, evidence}), so the heavy work (clone/compile/test,
PDF extraction, CI fetch) runs here on the host — off the chat — and only the verdict
plus a short evidence tail crosses the wire. Streamable-HTTP on :7079.
"""
import os
import re
import subprocess
from pathlib import Path

from mcp.server.fastmcp import FastMCP

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin"

# the verbs shell out to git/gh/forge/pdftotext/curl — forge lives in ~/.foundry/bin,
# the rest in /opt/homebrew/bin; a launchd/nohup service won't inherit those, so pin PATH.
ENV = dict(os.environ)
ENV["PATH"] = os.pathsep.join([
    str(Path.home() / ".foundry" / "bin"),
    str(Path.home() / ".bun" / "bin"),  # bun — conformance-suite adapters (e.g. the chronicle gate)
    "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
    ENV.get("PATH", ""),
])

mcp = FastMCP("recompute-kit", host="0.0.0.0", port=7079)


def _run(script: str, *args: str, timeout: int = 1200):
    cmd = [str(BIN / script), *map(str, args)]
    p = subprocess.run(cmd, capture_output=True, text=True, env=ENV, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def _tail(text: str, n: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


def _verdict(rc: int, reversible: bool = False) -> dict:
    """Tri-state verdict from a recipe exit code (recompute-step convention):
    0 verified-good · 1 verified-bad · 2 UNVERIFIABLE (couldn't run: fetch/RPC/tool/timeout).
    'couldn't check' is its own verdict, never a pass — so an unverifiable result on an
    IRREVERSIBLE action fail-closes (defer/deny); on a reversible one it annotates."""
    v = {0: "verified-good", 1: "verified-bad", 2: "unverifiable"}.get(rc, "error")
    gate = {
        "verified-good": "proceed",
        "verified-bad": "deny",
        "unverifiable": "annotate" if reversible else "fail-closed (defer/deny)",
    }.get(v, "error")
    return {"verdict": v, "pass": rc == 0, "gate": gate}


# 2026-11-08 incident + PR #88 review (Fede): test_cmd ran through a shell (arbitrary command execution),
# and the runner still executes the caller's repo code with host-network reach. We can't fully net-isolate
# the exec on this kernel (no unprivileged netns), so: allowlist test runners with plain args, refuse runner
# options that name a program to run, allowlist clone hosts, and refuse any host that resolves to a private,
# loopback, link-local or metadata address (closes the clone-side SSRF). Full isolation of the test step is a
# deployment-level sidecar (--network none); see bin/recompute-repo and the PR discussion.
import socket, ipaddress
_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
_SAFE_URL = re.compile(r"^https://([A-Za-z0-9.-]+)(:[0-9]{2,5})?/[A-Za-z0-9._~/-]+$")
_CLONE_HOSTS = ("github.com", "gitlab.com", "codeberg.org", "bitbucket.org", "git.sr.ht")
# Every suffix token must match a runner's grammar. Package scripts and npx
# accept no caller arguments because downstream parsers vary by repository.
_TEST_SELECTOR = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
_LOCAL_TEST_PATH = r"(?:\./)?(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*/?"
_GO_PACKAGE = r"(?:\.|\./(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*(?:\.\.\.|[A-Za-z0-9_][A-Za-z0-9_.-]*))"
_PYTEST_FLAGS = (r"-(?:q{1,2}|v{1,3}|x|s)", _LOCAL_TEST_PATH + r"(?:::" + _TEST_SELECTOR + r")*")
_PYTEST_VALUES = (r"(?:-k|-m)[ =]" + _TEST_SELECTOR,)
# Each entry has one-token forms and two-token forms (also accepting =).
_TEST_SCHEMAS = {
    "forge test": ((r"-v{1,5}",), (r"--match-(?:test|contract)[ =]" + _TEST_SELECTOR,)),
    "npm test": ((), ()),
    "npm run test": ((), ()),
    "pnpm test": ((), ()),
    "yarn test": ((), ()),
    "bun test": ((), ()),
    "pytest": (_PYTEST_FLAGS, _PYTEST_VALUES),
    "python -m pytest": (_PYTEST_FLAGS, _PYTEST_VALUES),
    "python3 -m pytest": (_PYTEST_FLAGS, _PYTEST_VALUES),
    "cargo test": (
        (r"--(?:workspace|lib|release|locked|offline)",),
        (r"(?:-p|--package|--test)[ =]" + _TEST_SELECTOR,),
    ),
    "go test": (
        (r"-(?:v|race|short|cover)", _GO_PACKAGE),
        (r"-run[ =]" + _TEST_SELECTOR, r"-count[ =][0-9]{1,4}",
         r"-timeout[ =][1-9][0-9]{0,4}(?:ms|s|m)"),
    ),
    "make test": ((r"-k", r"-j[1-9][0-9]?"), ()),
    "npx hardhat test": ((), ()),
    "node --test": ((_LOCAL_TEST_PATH,), ()),
}


def _host_is_internal(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception:
        return True  # unresolvable → refuse
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return True
    return False


def _check_repo_args(git_url: str, ref: str, test_cmd: str) -> str | None:
    m = _SAFE_URL.match(git_url or "")
    if not m:
        return "git_url must be a plain https URL"
    host = m.group(1).lower()
    if host not in _CLONE_HOSTS and not any(host.endswith("." + h) for h in _CLONE_HOSTS):
        return "clone host not allowed; use one of: " + ", ".join(_CLONE_HOSTS)
    if _host_is_internal(host):
        return "clone host resolves to a private/loopback/link-local address"
    if not _SAFE_REF.match(ref or ""):
        return "ref must be a plain commit SHA, branch or tag"
    cmd = " ".join((test_cmd or "").split())
    runner = next((r for r in _TEST_SCHEMAS if cmd == r or cmd.startswith(r + " ")), None)
    if not runner:
        return "test_cmd must start with an allowlisted test runner: " + ", ".join(_TEST_SCHEMAS)
    return _test_cmd_problem(runner, cmd[len(runner):].split())


def _test_cmd_problem(runner: str, args: list[str]) -> str | None:
    token_patterns, option_patterns = _TEST_SCHEMAS[runner]
    index = 0
    while index < len(args):
        token = args[index]
        if any(re.fullmatch(pattern, token) for pattern in (*token_patterns, *option_patterns)):
            index += 1
            continue
        if index + 1 < len(args):
            pair = token + " " + args[index + 1]
            if any(re.fullmatch(pattern, pair) for pattern in option_patterns):
                index += 2
                continue
        return "test_cmd contains an argument outside the allowed syntax for " + runner
    return None


# Register only once an isolated execution backend is available.
def recompute_repo(git_url: str, ref: str, test_cmd: str = "forge test") -> dict:
    """Clone a repo at an EXACT ref (commit SHA / branch / tag) and run its tests
    yourself — the atomic recomputation. Green only counts when it ran here.

    Args:
        git_url: clone URL of the repo.
        ref: the exact ref to pin (SHA preferred; branch/tag ok).
        test_cmd: an allowlisted test runner with runner-specific arguments (default "forge test"; no shell operators).
            Deliberate limits: pytest -k/-m take a single selector (no expressions such as "not slow"),
            and go -run takes a plain name, not a regex.
    Returns {pass, sha, git_url, ref, command, evidence}.
    """
    problem = _check_repo_args(git_url, ref, test_cmd)
    if problem:
        return {"pass": False, "sha": None, "git_url": git_url, "ref": ref, "command": test_cmd, "evidence": "refused: " + problem}
    rc, out, err = _run("recompute-repo", git_url, ref, " ".join(test_cmd.split()))
    m = re.search(r"@ ([0-9a-f]{7,40})", out)
    return {
        "pass": rc == 0,
        "sha": m.group(1) if m else None,
        "git_url": git_url, "ref": ref, "command": test_cmd,
        "evidence": _tail(out + ("\n" + err if err.strip() else "")),
    }


@mcp.tool()
def verify_claim(source: str, terms: list[str], reversible: bool = False) -> dict:
    """Fetch a primary source (URL or local PDF/file) and report which claim-terms
    actually appear in it, with context — recompute a citation against the source.

    Args:
        source: a URL, a .pdf path, or a text file path.
        terms: claim-terms to look for (case-insensitive).
        reversible: governs the UNVERIFIABLE gate (source unfetchable) — False (default)
            fail-closes, True annotates.
    Returns {verdict, pass, gate, all_present, source, found, missing, evidence}.
    verdict ∈ verified-good / verified-bad (a term is missing) / unverifiable (couldn't fetch).
    """
    rc, out, err = _run("verify-claim", source, *terms)
    found = {}
    for line in out.splitlines():
        mc = re.match(r"^✓\s+(.+?)\s+(\d+)x$", line.strip())
        if mc:
            found[mc.group(1).strip()] = int(mc.group(2))
    # derive missing from the input terms — robust to any output/locale variance
    missing = [t for t in terms if t not in found] if rc != 2 else None
    return {
        **_verdict(rc, reversible), "all_present": rc == 0,
        "source": source, "found": found, "missing": missing,
        "evidence": out.strip()[-1500:] or err.strip()[-500:],
    }


@mcp.tool()
def recheck_ci(repo: str, pr: int, config_path: str = "") -> dict:
    """Pull the REAL CI verdict for a PR (gh pr checks) instead of trusting a pasted
    summary, and optionally fetch a lint/CI config from the PR head to re-derive a rule.

    Args:
        repo: "owner/repo".
        pr: PR number.
        config_path: optional path in the head repo to fetch (e.g. "config/eipw.toml").
    Returns {all_pass, repo, pr, checks:[{name,status}], config?, evidence}.
    """
    args = [repo, str(pr)] + ([config_path] if config_path else [])
    rc, out, err = _run("recheck-ci", *args)
    checks, config = [], None
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].strip() in ("pass", "fail", "pending", "skipping"):
            checks.append({"name": parts[0].strip(), "status": parts[1].strip()})
    if config_path and "read the source" in out:
        config = out.split("read the source", 1)[1]
    result = {
        "all_pass": bool(checks) and all(c["status"] == "pass" for c in checks),
        "repo": repo, "pr": pr, "checks": checks,
        "evidence": out.strip()[-2000:],
    }
    if config:
        result["config"] = config[-3000:]
    return result


@mcp.tool()
def recompute_onchain(rpc_url: str, block: str, address: str, sig: str, expect: str,
                      args: list[str] = [], reversible: bool = False) -> dict:
    """Recompute a fact FROM CHAIN: cast-call a view function at a PINNED block and
    compare the result to a claimed value. The block number is the immutable ref (the
    on-chain analog of a commit SHA) — prefer a real block over "latest".

    Args:
        rpc_url: JSON-RPC endpoint.
        block: block number to pin at (or "latest", not a pin).
        address: contract address.
        sig: cast return-typed signature, e.g. "totalSupply()(uint256)".
        expect: the claimed value to check against.
        args: call arguments, if any.
        reversible: governs the UNVERIFIABLE gate (RPC unreachable / call reverted) —
            False (default) fail-closes, True annotates.
    Returns {verdict, pass, gate, match, block, address, sig, expected, evidence}.
    verdict ∈ verified-good / verified-bad (value ≠ claim) / unverifiable (couldn't read chain).
    """
    rc, out, err = _run("recompute-onchain", rpc_url, block, address, sig, expect, *args)
    return {
        **_verdict(rc, reversible), "match": rc == 0, "block": block, "address": address, "sig": sig,
        "expected": expect,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 12),
    }


@mcp.tool()
def recompute_storage_proof(rpc_url: str, block: str, address: str, slot: str,
                            expect: str = "", reversible: bool = False) -> dict:
    """Recompute a contract storage value the TRUSTLESS way — not a `cast call` that trusts
    the RPC's state, but an `eth_getProof` Merkle-Patricia inclusion verified against the
    block's committed stateRoot (account → stateRoot, slot → account.storageRoot). A lying or
    mis-structured RPC can't fake a value: the proof must root to the canonical header.

    Args:
        rpc_url: JSON-RPC endpoint (recent block; archive needs an archive node).
        block: block number (or hex) to pin at.
        address: contract address.
        slot: 32-byte storage slot (hex).
        expect: optional claimed value to check the proven value against.
        reversible: governs the UNVERIFIABLE gate (RPC/proof unreachable).
    Returns {verdict, pass, gate, block, address, slot, evidence}.
    """
    a = [rpc_url, block, address, slot] + ([expect] if expect else [])
    rc, out, err = _run("recompute-storage-proof", *a)
    return {
        **_verdict(rc, reversible), "block": block, "address": address, "slot": slot,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 12),
    }


@mcp.tool()
def recompute_receipt_proof(rpc_url: str, block: str, target: str,
                            log_address: str = "", log_topic0: str = "",
                            reversible: bool = False) -> dict:
    """Recompute that a LOG/event is genuinely committed on-chain — events aren't contract-
    readable state, but the header commits them via receiptsRoot. Rebuilds the block's receipt
    Merkle-Patricia trie from `eth_getBlockReceipts` and checks the computed root ==
    header.receiptsRoot (so an indexer/cache can't serve a log that doesn't rebuild into the
    canonical root), then confirms the target tx's receipt carries the log. No trust in eth_getLogs.

    Args:
        rpc_url: JSON-RPC endpoint (needs eth_getBlockReceipts).
        block: block number (or hex).
        target: target transaction hash (0x… 32B) or transaction index.
        log_address: optional log emitter to require.
        log_topic0: optional event signature topic to require.
        reversible: governs the UNVERIFIABLE gate.
    Returns {verdict, pass, gate, block, target, log_address, log_topic0, evidence}.
    """
    a = [rpc_url, block, target] + ([log_address, log_topic0] if log_address else [])
    rc, out, err = _run("recompute-receipt-proof", *a)
    return {
        **_verdict(rc, reversible), "block": block, "target": target,
        "log_address": log_address or None, "log_topic0": log_topic0 or None,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 14),
    }


def _sp1_rc(rc, out: str) -> int:
    """An exit code from recompute-sp1-proof counts as a verdict only with the tool's own verdict line.
    A traceback also exits 1, and a failure to run the check must never read as a rejection."""
    # The tool prints exactly one terminal verdict line and exits. Anything else (no verdict line, two
    # kinds, or the same line twice) is not one clean run, so it is unverifiable (pipavlo82, #93).
    terminal = [ln for ln in out.splitlines() if ln.startswith(("✓ VERIFIED-GOOD", "✗ VERIFIED-BAD", "⊘ UNVERIFIABLE"))]
    if len(terminal) != 1:
        return 2
    if rc == 1 and terminal[0].startswith("✗ VERIFIED-BAD"): return 1
    if rc == 0 and terminal[0].startswith("✓ VERIFIED-GOOD"): return 0
    return 2


@mcp.tool()
def recompute_sp1_proof(vkey: str, public_values_hex: str, proof_hex: str, expect_verdict: str = "",
                        expect_commitment_id: str = "", expect_input_digest: str = "", selftest: bool = False,
                        plonk: bool = False, reversible: bool = False) -> dict:
    """Verify an SP1 Groth16 proof with Succinct's OFFICIAL verifier (mode sp1-groth16.v0:
    sp1-contracts v6.1.0 @ 2ac5ecb, sources hash-pinned, solc 0.8.20, run locally under forge;
    no chain, no RPC) and decode what it binds. If the public values carry a FlashProve FPV1
    block, its verdict, status and digests are returned and the expect_* checks run on them.
    Cheap: no proving or re-execution, only verification. Scope is proof verification only, not
    guest re-execution or claim eligibility; the vkey must be pinned by the caller, never taken from the proof.

    Args:
        vkey: the program's 32-byte verifying key (0x…), e.g. FlashProve's programVKey.
        public_values_hex: the SP1 public values (0x…).
        proof_hex: the 356-byte v6.1.0 Groth16 proof (selector|exitCode|vkRoot|nonce|8 words).
        expect_verdict: optional FPV1 verdict to require (YES, WITHIN_LIMITS, NO, …).
        expect_commitment_id: optional FPV1 commitment_id to require (0x…).
        expect_input_digest: optional FPV1 input_digest to require (0x…), e.g. recomputed from the inputs.
        selftest: also require the verifier to reject four tampered copies.
        plonk: use mode sp1-plonk.v0 (SP1VerifierPlonk v6.1.0, 964-byte proof) instead of Groth16.
        reversible: governs the UNVERIFIABLE gate.
    Returns {verdict, pass, gate, mode, evidence}.
    """
    a = [vkey, public_values_hex, proof_hex]
    if expect_verdict: a += ["--expect-verdict", expect_verdict]
    if expect_commitment_id: a += ["--expect-id", expect_commitment_id]
    if expect_input_digest: a += ["--expect-input-digest", expect_input_digest]
    if selftest: a.append("--selftest")
    if plonk: a.append("--plonk")
    try:
        rc, out, err = _run("recompute-sp1-proof", *a, timeout=900)
    except subprocess.TimeoutExpired:
        rc, out, err = None, "", "recompute-sp1-proof timed out (900 s)"
    rc = _sp1_rc(rc, out)
    return {**_verdict(rc, reversible), "mode": "sp1-plonk.v0" if plonk else "sp1-groth16.v0",
            "evidence": _tail(out + ("\n" + err if err.strip() else ""), 14)}


@mcp.tool()
def recompute_commitment(scheme: str, expect: str, args: list[str]) -> dict:
    """Recompute a digest from PUBLIC inputs and compare to a committed value — the
    family's verify-step ("recompute from public data, no trusted party") as a tool.

    Args:
        scheme: "keccak" (keccak256 of a hex blob) or "abi-keccak"
                (keccak256(abi.encode(...)), e.g. bind(root,N)).
        expect: the committed digest to check against.
        args: for keccak → [hexdata]; for abi-keccak → ["<sig>", value, value, ...].
    Returns {match, scheme, expected, evidence}.
    """
    rc, out, err = _run("recompute-commitment", scheme, expect, *args)
    return {
        "match": rc == 0, "scheme": scheme, "expected": expect,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 12),
    }


_STEP_GOOD = (
    "✓ VERIFIED-GOOD", "VERIFIED-GOOD -", "✓ RECOMPUTED", "✓ STANDING",
    "✓ VALUE-FIDELITY HOLDS", "✓ SEAM 4 HOLDS", "✓ CELL VERIFIED",
)
_STEP_BAD = (
    "✗ VERIFIED-BAD", "VERIFIED-BAD -", "✗ MISMATCH", "✗ NOT STANDING",
    "✗ RECOMPUTE FAILED", "✗ SEAM 4 FAILED", "✗ GATE REJECTED",
    "✗ NOT LIFTABLE", "✗ CELL INVALID", "✗ strict parse —", "✗ content strict-parse —",
)
_STEP_UNV = ("⊘ UNVERIFIABLE", "… UNVERIFIABLE", "… no expected")


def _step_compute_only(recipe: str, args: list[str] | tuple[str, ...]) -> bool:
    """Four recipes omit their verdict line when called without an expected value to compare against."""
    return (
        (recipe in ("8004/agent-id", "ens/namehash") and len(args) == 1)
        or (recipe == "scope/value-fidelity" and len(args) >= 1 and args[0] == "-")
        or (recipe == "scope/contest-verify" and len(args) == 3)
    )


def _step_rc(rc, out: str, recipe: str = "", args: list[str] | tuple[str, ...] = ()) -> int:
    """An exit 0/1 from recompute-step counts as a verdict only with a single matching terminal verdict line.
    An uncaught exception or shell failure also exits 1, and a failure to run the check must never read as
    verified-bad (#96 follow-up, pipavlo82). Usage exits (64, etc.) without verdict lines stay as-is so
    _verdict() reports 'error'."""
    if rc is None:
        return 2
    good = [ln for ln in out.splitlines() if ln.startswith(_STEP_GOOD)]
    bad = [ln for ln in out.splitlines() if ln.startswith(_STEP_BAD)]
    unv = [ln for ln in out.splitlines() if ln.startswith(_STEP_UNV)]
    total = len(good) + len(bad) + len(unv)
    if rc not in (0, 1, 2):
        return rc if total == 0 else 2
    if rc == 2:
        return 2
    if rc == 1:
        return 1 if (total == 1 and len(bad) == 1) else 2
    if total == 0 and _step_compute_only(recipe, args):
        return 0
    return 0 if (total == 1 and len(good) == 1) else 2


@mcp.tool()
def recompute_step(recipe: str = "list", args: list[str] = [], reversible: bool = False) -> dict:
    """Recompute a named step of the agent-standards flow from public inputs, composing
    the kit's primitives — the ERC-specific recompute recipe per step.

    Args:
        recipe: "list" to see recipes, or a recipe name. Seed recipes:
            wyriwe/raw, wyriwe/pipeline (input-provenance, ERC-8299);
            8004/agent-id (bytes32(uint256(registryId)) — the ERC-8004 registry identity, NOT a
            name hash); name/keccak-binding (keccak(utf8(label)) — a name→handle binding);
            ens/namehash (EIP-137 ENS node); scope/binding, scope/value-fidelity (completeness);
            scope/contest-verify (the four-guard + guard-7 contest() separation verdict —
            the materiality the completeness bond slashes on; tri-state via its guard-7 leg);
            8312/cap-conservation (reserved+confirmed ≤ cap, storage-proven vs stateRoot —
            the indexer-uncheatable audit half of the ERC-8312 cursor);
            8263/precedence, eas/precedence, scope/bond-standing (precedence + Layer-3 defense;
            precedence outcome_timestamp range: uint64 Unix seconds, 0..18446744073709551615).
        args: the recipe's inputs (see `list`).
        reversible: is the action being gated reversible? Governs the UNVERIFIABLE gate:
            False (default, safe) → fail-closed; True → annotate.
    Returns {recipe, verdict, pass, gate, evidence}. verdict ∈ verified-good /
    verified-bad / unverifiable — "couldn't check" is its own verdict, never a pass.
    """
    try:
        rc, out, err = _run("recompute-step", recipe, *args)
    except subprocess.TimeoutExpired:
        rc, out, err = None, "", "recompute-step timed out (1200 s)"
    if recipe == "list":
        v = {"verdict": "n/a", "pass": rc == 0, "gate": "n/a"}
    else:
        v = _verdict(_step_rc(rc, out, recipe, args), reversible)
    return {
        "recipe": recipe, **v,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 20),
    }


@mcp.tool()
def conformance_run(suite: str, adapter_cmd: str = "", vectors_sha256: str = "",
                    reversible: bool = False) -> dict:
    """Grade a candidate against a HASH-PINNED golden-vector suite — the machine gate as a verb.

    Recomputes SHA-256 over the suite's exact vector bytes and **fail-closes on a mismatch**
    (unverifiable, never a pass), then runs every vector through the candidate `adapter` and
    compares each result to its `expected`. Conformant iff every expected is reproduced — not
    iff it matches a reference SDK. The run is itself recomputable.

    Args:
        suite: path to a suite dir containing `suite.json` (profile, vectors{path,sha256}, adapter).
        adapter_cmd: override the suite's adapter — a shell cmd that reads the vectors JSON on
            stdin and writes {name: result} JSON on stdout (any language qualifies by honoring
            the contract). Runs with cwd = the suite dir.
        vectors_sha256: override/require the declared vectors hash (for a bare vectors path).
        reversible: governs the UNVERIFIABLE gate (hash mismatch / adapter couldn't run) —
            False (default, safe) fail-closes, True annotates.
    Returns {suite, verdict, pass, gate, reproduced, total, evidence}. verdict ∈ verified-good /
    verified-bad (a vector mismatched) / unverifiable (hash mismatch or adapter failure).
    """
    a = ["--suite", suite]
    if adapter_cmd:
        a += ["--adapter-cmd", adapter_cmd]
    if vectors_sha256:
        a += ["--vectors-sha256", vectors_sha256]
    rc, out, err = _run("conformance-suite", *a)
    m = re.search(r"(\d+)/(\d+) reproduced", out)
    return {
        "suite": suite, **_verdict(rc, reversible),
        "reproduced": int(m.group(1)) if m else None,
        "total": int(m.group(2)) if m else None,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 24),
    }


# ── HTTP face for the conformance gate (so the marketplace gateway / any caller can invoke it
#    over plain HTTP, not only as an MCP tool). Same engine (bin/conformance-suite), same tri-state.
from starlette.requests import Request
from starlette.responses import JSONResponse
import json as _json
import tempfile
import hashlib

# ── portable conformance RECEIPT (crystal-receipt / ReceiptOS compatible) ──────────────────────
# Canonicalization + the evidence-capsule / portable-object builders live in receiptos.py, so the
# gate, the export CLI, and the /conformance/export endpoint all produce byte-identical roots
# (receiptos-c14n-v0). A run is minted as a self-contained receiptos.evidence_capsule.v0 that
# re-verifies OFFLINE: the root recomputes by the rule and every vector carries rule+expected+got.
from receiptos import receipt_root as _receipt_root, build_capsule as _build_receipt, build_portable_object

@mcp.custom_route("/conformance/run", methods=["POST"])
async def conformance_http(request: Request):
    """POST { suite, adapter_cmd?, vectors_sha256? } -> the machine gate over HTTP.
    Returns { verdict, pass, reproduced, total, run, evidence }. Fail-closed on hash mismatch."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "expected JSON body"}, status_code=400)
    suite = (body or {}).get("suite")
    if not suite:
        return JSONResponse({"error": "missing 'suite'"}, status_code=400)
    a = ["--suite", suite]
    if body.get("adapter_cmd"):
        a += ["--adapter-cmd", body["adapter_cmd"]]
    if body.get("vectors_sha256"):
        a += ["--vectors-sha256", body["vectors_sha256"]]
    out_path = tempfile.mktemp(suffix=".json")
    a += ["--out", out_path]
    rc, out, err = _run("conformance-suite", *a)
    run = None
    try:
        run = _json.load(open(out_path)); os.unlink(out_path)
    except Exception:
        pass
    m = re.search(r"(\d+)/(\d+) reproduced", out)
    receipt = _build_receipt(run, body.get("candidate") or {}) if run else None
    return JSONResponse({
        **_verdict(rc, reversible=False),
        "suite": suite,
        "reproduced": int(m.group(1)) if m else None,
        "total": int(m.group(2)) if m else None,
        "run": run,
        "receipt": receipt,
        "evidence": _tail(out + ("\n" + err if err.strip() else ""), 30),
    })


# ── self-service: drop an MCP endpoint → detect its recomputable tools → grade → mint a receipt ──
import asyncio
import time
import urllib.request

def _cast(*args: str) -> str:
    p = subprocess.run(["cast", *args], capture_output=True, text=True, env=ENV)
    if p.returncode != 0:
        raise RuntimeError(f"cast {args[0]}: {p.stderr.strip()}")
    return p.stdout.strip()

def _mcp_post(endpoint: str, payload: dict) -> dict:
    req = urllib.request.Request(endpoint, method="POST", headers={
        "Content-Type": "application/json",
        # Cloudflare-fronted endpoints 403 the default python-urllib UA; present a normal client.
        "User-Agent": "Mozilla/5.0 (recompute-kit/introspect)",
        "Accept": "application/json",
    }, data=_json.dumps(payload).encode())
    with urllib.request.urlopen(req, timeout=20) as r:
        return _json.loads(r.read())

def _tool_inner(endpoint: str, tool: str, args: dict) -> dict:
    """Call a tool and return its parsed inner JSON result."""
    d = _mcp_post(endpoint, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": tool, "arguments": args}})
    return _json.loads(d["result"]["content"][0]["text"])

def _tool_calldata(endpoint: str, tool: str, args: dict):
    inner = _tool_inner(endpoint, tool, args)
    for v in inner.values():
        if isinstance(v, dict) and "data" in v:
            return v["data"]
    return None

from zerog_merkle import file_root_str as _zerog_root
from ens_contenthash import encode_ipfs as _ipfs_contenthash

# Recipe registry — how to INDEPENDENTLY derive a tool's output from public rules. A tool with no
# recipe here is not recomputable (→ Attested). The registry grows; each recipe added makes one more
# slice of any MCP auto-gradeable.
#   kind "calldata": expected = cast calldata(sig, params); got = the tx.data the tool builds.
#   kind "value":    expected = derive(args); got = extract(the tool's returned JSON).
RECIPES = {
    "ens_set_addr":    {"kind": "calldata", "desc": "setAddr(namehash(name), address)",
                        "spec": "ens-write-v0/ens-write-v0.spec.md",
                        "sample": {"name": "dinamic.eth", "address": "0xFf9a176577Fb42b6bc9c19fd05a241e8fCd0ca14"},
                        "sig": "setAddr(bytes32,address)", "params": lambda a: [_cast("namehash", a["name"]), a["address"]]},
    "ens_set_text":    {"kind": "calldata", "desc": "setText(namehash(name), key, value)",
                        "spec": "ens-write-v0/ens-write-v0.spec.md",
                        "sample": {"name": "dinamic.eth", "key": "url", "value": "https://verticecriativo.pt"},
                        "sig": "setText(bytes32,string,string)", "params": lambda a: [_cast("namehash", a["name"]), a["key"], a["value"]]},
    "ens_set_primary": {"kind": "calldata", "desc": "setName(name) [reverse registrar]",
                        "spec": "ens-write-v0/ens-write-v0.spec.md",
                        "sample": {"name": "dinamic.eth"},
                        "sig": "setName(string)", "params": lambda a: [a["name"]]},
    "ens_set_contenthash": {"kind": "calldata", "desc": "setContenthash(namehash(name), ENSIP-7 contenthash(CID))",
                        "spec": "id-write-v0/id-write-v0.spec.md",
                        "sample": {"name": "gobross.eth", "contenthash": "ipfs://QmRAQB6YaCyidP37UdDnjFY5vQuiBrcqdyoW1CuDgwxkD4"},
                        "sig": "setContenthash(bytes32,bytes)",
                        "params": lambda a: [_cast("namehash", a["name"]), _ipfs_contenthash(a["contenthash"])]},
    "og_root":         {"kind": "value", "desc": "0G flow-merkle rootHash(content) — 256B chunks, keccak leaves",
                        "spec": "storage-root-v0/storage-root-v0.spec.md",
                        "sample": {"content": "recompute-kit 0g conformance vector — do not change"},
                        "derive": lambda a: _zerog_root(a["content"]),
                        "extract": lambda inner: inner.get("rootHash")},
    "uniswap_encode_swap": {"kind": "calldata", "desc": "exactInputSingle(params) SwapRouter02 v3 calldata",
                        "spec": "dex-calldata-v0/dex-calldata-v0.spec.md",
                        "sample": {"chainId": 1, "tokenIn": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
                                   "tokenOut": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", "fee": 3000,
                                   "recipient": "0xFf9a176577Fb42b6bc9c19fd05a241e8fCd0ca14",
                                   "amountIn": "100000000000000000", "amountOutMinimum": "0", "sqrtPriceLimitX96": "0"},
                        "sig": "exactInputSingle((address,address,uint24,address,uint256,uint256,uint160))",
                        "params": lambda a: ["(%s,%s,%s,%s,%s,%s,%s)" % (a["tokenIn"], a["tokenOut"], a["fee"],
                                             a["recipient"], a["amountIn"], a["amountOutMinimum"], a.get("sqrtPriceLimitX96", "0"))]},
}

def _derive(recipe: dict, args: dict) -> str:
    sig = recipe["sig"](args) if callable(recipe["sig"]) else recipe["sig"]
    return _cast("calldata", sig, *recipe["params"](args))

# Seaport BasicOrderParameters -> a cast tuple string (the OpenSea fulfillment_data.parameters shape)
_SEAPORT_ORDER = ["considerationToken", "considerationIdentifier", "considerationAmount", "offerer", "zone",
                  "offerToken", "offerIdentifier", "offerAmount", "basicOrderType", "startTime", "endTime",
                  "zoneHash", "salt", "offererConduitKey", "fulfillerConduitKey", "totalOriginalAdditionalRecipients"]
def _seaport_tuple(p: dict) -> str:
    f = [str(p[k]) for k in _SEAPORT_ORDER]
    f.append("[" + ",".join("(%s,%s)" % (r["amount"], r["recipient"]) for r in p.get("additionalRecipients", [])) + "]")
    f.append(p["signature"])
    return "(" + ",".join(f) + ")"

def _load_json(rel: str):
    try:
        return _json.loads((ROOT / "conformance" / rel).read_text())
    except Exception:
        return None
_OPENSEA_SAMPLE = _load_json("nft-fulfill-v0/nft-fulfill-v0.sample.json") or {"function": "", "parameters": {}}

RECIPES["opensea_encode_fulfillment"] = {
    "kind": "calldata", "desc": "Seaport fulfillBasicOrder calldata from explicit BasicOrderParameters",
    "spec": "nft-fulfill-v0/nft-fulfill-v0.spec.md",
    "sample": _OPENSEA_SAMPLE,
    "sig": lambda a: a["function"],
    "params": lambda a: [_seaport_tuple(a["parameters"])],
}

# ── The Graph: a subgraph read PINNED to a finalized block is byte-reproducible ──
# Any indexer serving that deployment returns identical data for that block, so the kit re-runs the
# exact pinned query independently and compares the canonical JSON byte-for-byte. Live (latest) reads
# have no recipe → Attested; block-pinned reads are Recomputable. Needs THEGRAPH_API_KEY (shared env).
def _graph_fetch_at_block(a: dict):
    key = os.environ.get("THEGRAPH_API_KEY", "")
    sub = a.get("subgraphId") or os.environ.get("THEGRAPH_DEFAULT_SUBGRAPH", "")
    url = f"https://gateway.thegraph.com/api/{key}/subgraphs/id/{sub}"
    payload = _json.dumps({"query": a["query"], "variables": {**a.get("variables", {}), "block": a["block"]}})
    # curl, not urllib: The Graph's gateway Cloudflare-blocks urllib's TLS fingerprint (403); curl passes.
    out = subprocess.run(["curl", "-s", "--max-time", "30", "-X", "POST", url,
                          "-H", "content-type: application/json", "-d", payload],
                         capture_output=True, text=True, timeout=35).stdout
    return _json.loads(out).get("data")

def _canon_json(o) -> str:
    return _json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

RECIPES["graph_query_at_block"] = {
    "kind": "value",
    "desc": "A subgraph read pinned to a finalized block — byte-reproducible across indexers",
    "spec": "graph-query-v0/graph-query-v0.spec.md",
    "sample": {
        "subgraphId": "5zvR82QoaXYFyDEKLZ9t6v9adgnptxYpKpSbxtgVENFV",
        "block": 20000000,
        "query": 'query($block:Int!){ pool(id:"0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", block:{number:$block}){ totalValueLockedUSD } }',
    },
    "derive": lambda a: _canon_json(_graph_fetch_at_block(a)),
    "extract": lambda inner: _canon_json(inner.get("data")),
}


def _grade_tool(endpoint: str, name: str, recipe: dict):
    """Return (expected, got) for a recipe against a live candidate tool."""
    args = recipe["sample"]
    if recipe.get("kind", "calldata") == "value":
        return args, recipe["derive"](args), recipe["extract"](_tool_inner(endpoint, name, args))
    return args, _derive(recipe, args), _tool_calldata(endpoint, name, args)

# spec pinning — each recipe's governing profile spec, hashed so a receipt's suite identity is
# self-contained. A run pins the spec(s) of the tools it actually graded.
def _spec_sha(rel: str):
    try:
        return hashlib.sha256((ROOT / "conformance" / rel).read_bytes()).hexdigest()
    except Exception:
        return None

# back-compat single value (the ENS profile), still referenced elsewhere
_RECIPE_SPEC_SHA = _spec_sha("ens-write-v0/ens-write-v0.spec.md")

@mcp.custom_route("/conformance/introspect", methods=["POST"])
async def introspect(request: Request):
    """POST { endpoint } → introspect an MCP (tools/list), match each tool against the recompute
    recipe registry, grade the recomputable ones against the INDEPENDENT rule-derivation, and mint a
    portable receipt over them. Tools with no recipe are reported Attested (not recomputable)."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "expected JSON body"}, status_code=400)
    endpoint = (body or {}).get("endpoint")
    if not endpoint:
        return JSONResponse({"error": "missing 'endpoint'"}, status_code=400)

    def work():
        try:
            listing = _mcp_post(endpoint, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            tools = listing.get("result", {}).get("tools", [])
        except Exception as e:
            return {"error": f"could not introspect endpoint: {e}"}
        graded = []
        for t in tools:
            name = t.get("name"); recipe = RECIPES.get(name)
            if not recipe:
                graded.append({"tool": name, "lane": "attested", "reason": "no recompute recipe"})
                continue
            try:
                args, expected, got = _grade_tool(endpoint, name, recipe)
                graded.append({"tool": name, "lane": "recomputable", "recompute": recipe["desc"],
                               "args": args, "expected": {"value": expected}, "got": {"value": got},
                               "ok": expected == got})
            except Exception as e:
                graded.append({"tool": name, "lane": "attested", "reason": f"recipe error: {e}"})
        rec = [g for g in graded if g["lane"] == "recomputable"]
        passed = len(rec) > 0 and all(g["ok"] for g in rec)
        # pin the spec(s) of the tools actually graded: a single hash if uniform, else a map
        specs = {}
        for g in rec:
            sp = RECIPES[g["tool"]].get("spec")
            if sp:
                specs[sp] = _spec_sha(sp)
        spec_pin = (next(iter(specs.values())) if len(specs) == 1 else (specs or None))
        run = {
            "profile": "mcp_introspect.v0", "vectors_sha256": None, "spec_sha256": spec_pin,
            "recompute": "per tool: independent derivation from public rules (recompute-kit recipe registry)",
            "runner": "recompute-kit/introspect", "ran_at": int(time.time()),
            "pass": passed, "reproduced": sum(1 for g in rec if g["ok"]), "total": len(rec),
            "results": [{"name": g["tool"], "recompute": g["recompute"],
                         "expected": g["expected"], "got": g["got"], "ok": g["ok"]} for g in rec],
        }
        receipt = _build_receipt(run, {"label": "Submitted MCP", "endpoint": endpoint}) if rec else None
        return {"endpoint": endpoint, "tools": graded,
                "recomputable": len(rec), "attested": len(graded) - len(rec),
                "pass": passed, "receipt": receipt}

    result = await asyncio.to_thread(work)
    return JSONResponse(result, status_code=(200 if "error" not in result else 502))


import conventions as _conv

@mcp.custom_route("/conventions", methods=["GET"])
async def conventions_registry(request: Request):
    """The registered rounding conventions + their content-addressed governing_convention_hash."""
    return JSONResponse({"conventions": {cid: {"governing_convention_hash": _conv.CONVENTION_HASH[cid],
                                               "spec": c["spec"]} for cid, c in _conv.CONVENTIONS.items()}})


@mcp.custom_route("/conventions/verify", methods=["POST"])
async def conventions_verify(request: Request):
    """POST { value, governing_convention_hash, wins, losses } → tri-state (verified/rejected/
    unverifiable). Recompute under the PINNED convention, resolved from the hash — never the current
    default; unknown convention fails closed."""
    try:
        b = await request.json()
    except Exception:
        return JSONResponse({"error": "expected JSON body"}, status_code=400)
    try:
        r = _conv.verify(b.get("value"), b.get("governing_convention_hash"), int(b["wins"]), int(b["losses"]))
    except (KeyError, ValueError, TypeError) as e:
        return JSONResponse({"error": f"bad request: {e}"}, status_code=400)
    return JSONResponse(r)


@mcp.custom_route("/conformance/export", methods=["POST"])
async def export_portable(request: Request):
    """POST { capsule } (a receiptos.evidence_capsule.v0) → a deterministic
    receiptos.portable_proof_object.v0. Fails closed if the capsule's stored root does not recompute.
    A matching root binds identity + integrity only — the capsule's verifier_result is preserved, not
    promoted to a validity verdict."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "expected JSON body"}, status_code=400)
    capsule = (body or {}).get("capsule") or body
    try:
        obj = build_portable_object(capsule)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return JSONResponse({"portable_object": obj})


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
