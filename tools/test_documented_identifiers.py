#!/usr/bin/env python3
"""Every hash and address quoted in a .md must be accounted for, offline.

A documented identifier is a claim like any other. The convention hashes in
`BASIS_POINTS_CUTOVER_MATRIX.md` are DERIVED values -- `sha256` over a convention descriptor in
`mcp/conventions.py` -- so editing a descriptor silently invalidates the document that quotes the
old digest, and nothing noticed. That is the ordinary drift this repo exists to catch, in prose.

So each identifier must fall into exactly one declared account:

  DERIVED   a 32-byte hash that `mcp.conventions.resolve()` still resolves. Recomputed here from
            the descriptor, never read back from the document that quotes it.
  PINNED    a 32-byte HASH whose exact value a running check is SHOWN TO BE SENSITIVE TO. That is the
            whole claim, and it is narrower than "a check compares this field". Both required:
            (1) it appears in a vectors file a suite DECLARES (suite.json vectors.path or
            checks[].vectors.path) and the canonical runner RUNS (not excused in uncovered.json); and
            (2) the SUBSTITUTION CONTROL refutes: in a throwaway copy of the repo, the declaring check
            passes as is, and with this hash replaced by a different same-length value (and the copy's
            vectors.sha256 re-pinned, so a digest mismatch cannot be what goes red) the same check
            REFUTES (runner kind SUITE). Membership alone established only that the file contains the
            hash: a hash in a note field no comparison reads was counted PINNED (chugarchugarr, #81
            review, 2026-12-03). DRIFT, RUNNER or NOT COVERED after substitution is not a refutation.
            The hash is matched as a WHOLE hex token, never as a substring: a note whose hex was the
            prefix of a longer compared value pinned through that value (babyblueviper1, #100 review).
            What PINNED does NOT establish, stated rather than implied (pipavlo82, #100 review):
            WHICH field or comparison reacted (every occurrence of the token in the file is replaced
            together), that the comparison is the intended one, or that the red came from a comparison
            at all rather than another failure the changed value caused, e.g. a checker that digests
            its own vectors file. Binding to a field needs the check to declare the field it compares. Presence in some file under conformance/ is not enough: a file
            no manifest declares is executed by nothing (Pavlo, #81 review, 2 Nov). Hashes only, deliberately: a suite ENFORCES a hash by recomputing and
            comparing, whereas an address in a corpus is merely recorded. Letting an address count
            as "pinned" would be the containment-for-enforcement swap that this repo keeps paying
            for -- and it showed up here as a control that did not bite, because dropping the
            TruthAnchor's ONCHAIN entry silently reclassified it PINNED instead of reporting it.
  OUTSIDE_CI  a hash that a repo tool enforces but CI cannot run (e.g. it needs foundry `cast`). Declared
            with the file it sits in and the command to check it by hand; the file is checked here to
            still carry it, so the declaration cannot go stale. Found when PINNED was tightened (#81 review):
            the agent-flow convention hash was "pinned" only by sitting in a file no CI step runs.
  ONCHAIN   a fact no offline check can settle -- a transaction hash, a deployed address. Declared
            WITH the chain and block to check it against, because "we cannot verify this here" has
            to be written down rather than inferred from the absence of a check.
  FILE      a BARE 64-hex digest (no 0x, the way READMEs quote file digests) that is the sha256 of a
            file tracked in this repo TODAY. Recomputed here from the bytes, so editing that file
            leaves the quoted digest unaccounted, and this check goes red. (zexoverz, #81 review: a
            newline added to the erc8275 vectors file left `--vectors-sha256 01d354ec...` stale, and
            the 0x-only sweep stayed green.)
  EXTERNAL  a bare digest of an artifact OUTSIDE this repo (another repo's file at a pinned commit, a
            profile digest computed by another tool). Declared with where to recompute it, for the same
            reason as ONCHAIN.

A bare digest is first tried as a 32-byte hash (DERIVED, PINNED, OUTSIDE_CI, ONCHAIN), then FILE, then
EXTERNAL; anything else fails.

⚠ This test is deliberately OFFLINE. It does not reach an RPC: CI must not go red because a public
endpoint rate-limited us, and a network failure must not be able to look like a stale document.
The ONCHAIN entries below carry what a human needs to re-verify them by hand, and the one-off
verification done when this was written is recorded in each comment.

Found while sweeping the board item "stale contract addresses in READMEs -- 6 distinct addresses,
3 live on mainnet and 3 have no code". That count was wrong, and so was the conclusion: four of the
six were the first 40 hex characters of 32-byte HASHES, matched by an unanchored
`0x[a-fA-F0-9]{40}` and then queried as addresses. Of course they had no code. There are two
addresses and four hashes, and nothing was stale. The regexes here are `\\b`-anchored and classified
by length so that mistake cannot recur.
"""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "mcp"))
sys.path.insert(0, str(ROOT / "tools"))
import conventions  # noqa: E402
from run_conformance import load_declared_uncovered  # noqa: E402  (the runner's own list of excused suites)

HASH = re.compile(r"0x[0-9a-fA-F]{64}\b")
# A bare 64-hex digest, as a whole token: not glued to more hex on either side (a signature or a
# longer blob), and not the tail of a 0x-prefixed hash, which HASH already reads.
BARE = re.compile(r"(?<![0-9a-fA-Fx])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}\b")

# Identifiers that no offline check can settle. Each says where to verify it by hand.
ONCHAIN = {
    # Verified by hand 2026-10-14 against Ethereum mainnet: tx exists in block 25646404, to =
    # the TruthAnchor below, from = 0xFf9a176577Fb42b6bc9c19fd05a241e8fCd0ca14, status 1 (success).
    "0x469655a08accf0300def211bf0c9ebd463e65b89f4ede1ac372ed2796e7ba916":
        "Ethereum mainnet · anchor tx · block 25646404 · cast tx <hash>",
    # Verified by hand 2026-10-14: has code on Ethereum mainnet (cast code).
    "0x1e2a118a2bf1c240ae6fde187c07f905d360f094":
        "Ethereum mainnet · TruthAnchor (OCP record(bytes32)) · cast code <address>",
    # Verified by hand 2026-10-14 on 0G mainnet (evmrpc.0g.ai): EOA, no code, nonce 0 — consistent
    # with an off-chain 0G Compute RESPONSE SIGNER, which signs messages and need never transact.
    # The claim about it is a signature over a response, which tee-inference-enclave-v0's vectors
    # pin; it is not a claim about chain state.
    "0xa46ea4fc5889ad35a1487e1ed04dccfa872146b9":
        "0G mainnet · 0G Compute response signer (EOA, off-chain signer) · "
        "pinned by conformance/tee-inference-enclave-v0 vectors",
}


# Bare digests of artifacts outside this repo. Each says where to recompute it by hand.
EXTERNAL = {
    "280b6c8106e288f1c9db4535b85bb7ff04a52d4fa8507be27ed5903b80a14782":
        "pipavlo82/crystal-receipt@13187b29 · docs/CHRONICLE_CHECKPOINT_CONTINUITY_V0.md · sha256",
    "63f1ad56b6a8a5099a12afbacd511c1271f50b1af6ef674a12b7aeb28850ad85":
        "pipavlo82/ERCs@7a9e63a80bce04db53c6550103c1d41eca35f3d1 · ERCS/erc-8404.md · sha256",
    "97799403d8eb96c046930396c39e0f1c3e76d6c35fd0435937446ce844bd4dae":
        "pipavlo82/recomputable-verification-receipts@9dd36e882dd372f264b77b179130948aa5adcbde · "
        "conformance/rvr-v0/rvr.schema.json · sha256",
    "81077ddbf50624bc70941cf53a4f542604e926a653d7fcb3a36310ff5430b973":
        "pipavlo82/recomputable-verification-receipts@9dd36e882dd372f264b77b179130948aa5adcbde · "
        "docs/spec/RECOMPUTABLE_VERIFICATION_RECEIPTS_V0.md · sha256",
    "51f79442e96339ca45e9e6cc0c8232833efbee20e7480df00987dbc97da72948":
        "pipavlo82/recomputable-verification-receipts@9dd36e882dd372f264b77b179130948aa5adcbde · "
        "native profile digest of rvr-generic-sha256-equals-v0 (computed by that repo's tooling)",
}


# Hashes a repo tool enforces but CI cannot run. Each names the file that carries it and how to check it by hand.
OUTSIDE_CI = {
    "0xe4cccdfecd0a29a1703e51995883a27c58cd3edf07ea6a2070ffc912520644a5": (
        "conformance/agent-flow.vectors.json",
        "agent-flow rounding_convention.hash; enforced by bin/conformance (its structural gate: 'does your convention "
        "hash match'), which needs foundry cast, so CI does not run it · check by hand: bin/conformance"),
}


def tracked(pattern):
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", pattern],
                         capture_output=True, text=True, check=True).stdout.split()
    return [ROOT / p for p in out]


def enforced_vector_files():
    """-> {file: suite} for the vectors files a suite declares AND the canonical runner runs.

    Declared = vectors.path and every checks[].vectors.path in the suite's suite.json (the same
    declared set run_conformance.undeclared_json_files uses; spec.path is normative material pinned
    by digest, not vectors compared at run time, so it does not count). A suite excused in
    conformance/uncovered.json is not run by CI, so its vectors do not enforce anything there."""
    # (never run, acknowledged undeclared files, live-only within their review date): the 1st and 3rd are not run by CI;
    # the 2nd still runs its declared vectors, and its undeclared files are excluded by the declared-path rule below
    not_run, _undeclared_ok, live_only = load_declared_uncovered()
    excused = set(not_run) | set(live_only)
    out = {}
    for man in tracked("conformance/*/suite.json"):
        suite = man.parent.name
        if suite in excused:
            continue
        try:
            m = json.loads(man.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for v in [m.get("vectors")] + [c.get("vectors") for c in (m.get("checks") or []) if isinstance(c, dict)]:
            if isinstance(v, dict) and isinstance(v.get("path"), str):
                f = (man.parent / v["path"]).resolve()
                if f.is_file() and ROOT in f.parents:
                    out[f] = suite
    return out


def pinned_in(identifier, texts):
    """-> the files among `texts` ({file: lowercased text}) that carry the hash, matched on its bare hex
    (a vectors file may or may not write the 0x)."""
    bare = identifier.lower().removeprefix("0x")
    return sorted(str(f.relative_to(ROOT)) if isinstance(f, Path) else str(f) for f, t in texts.items() if bare in t)


ENFORCED = enforced_vector_files()
ENFORCED_TEXT = {f: f.read_text(encoding="utf-8", errors="replace").lower() for f in ENFORCED}


def pinned_in_a_corpus(identifier):
    """-> the enforced vectors files (declared and run) that carry this hash."""
    return pinned_in(identifier, ENFORCED_TEXT)


_SHIFT = str.maketrans("0123456789abcdefABCDEF", "123456789abcdef0BCDEF0")


def _token(bare):
    """The hash's hex as a WHOLE token: not preceded or followed by another hex digit, so a 32-byte
    hash never matches inside a longer value (a signature, a 64-byte blob) that merely starts with it."""
    return re.compile(r"(?<![0-9a-fA-F])" + re.escape(bare) + r"(?![0-9a-fA-F])", re.I)
_COPY_IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache", ".mypy_cache")


def _load_runner(root):
    """The runner module loaded FROM `root`, so its ROOT/CONFORMANCE point into that tree."""
    spec = importlib.util.spec_from_file_location(f"_rc_{abs(hash(str(root)))}", Path(root) / "tools" / "run_conformance.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod      # dataclasses resolve their module through sys.modules
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return mod


def substitution_refutes(identifier, root, vec_rel, suite, repin=True):
    """-> (refuted: bool, detail). Copies `root`, runs the check(s) of `suite` that read `vec_rel`
    unmodified (must pass), then replaces every occurrence of the hash's hex in that file with a
    different same-length hex value, re-pins vectors.sha256 for that file in the copy's suite.json
    (unless repin=False, used only by the control that shows a digest red is not counted), and runs
    them again. Refuted only if a check that passed before now fails with runner kind SUITE."""
    bare = identifier.lower().removeprefix("0x")
    other = bare.translate(_SHIFT)
    with tempfile.TemporaryDirectory(prefix="pinned-substitution-") as t:
        copy = Path(t) / "repo"
        shutil.copytree(root, copy, ignore=_COPY_IGNORE, symlinks=True)
        rc = _load_runner(copy)
        d = copy / "conformance" / suite
        vf = (copy / vec_rel).resolve()
        manifest = json.loads((d / "suite.json").read_text(encoding="utf-8"))

        def units_reading_file():
            return [(label, m) for label, m in rc.check_units(d, json.loads((d / "suite.json").read_text(encoding="utf-8")))
                    if isinstance(m.get("vectors"), dict) and isinstance(m["vectors"].get("path"), str)
                    and (d / m["vectors"]["path"]).resolve() == vf]

        units = units_reading_file()
        if not units:
            return False, f"no check of {suite} reads {vec_rel}"
        before = {label: rc._run_one(d, m, label) for label, m in units}
        passing = [label for label, r in before.items() if r.ok]
        if not passing:
            return False, "the declaring check does not pass unmodified (" + "; ".join(
                f"{l}: {r.kind}" for l, r in before.items()) + "), so a red after substitution would prove nothing"

        text = vf.read_text(encoding="utf-8")
        new = _token(bare).sub(lambda mt: mt.group(0).translate(_SHIFT), text)
        if new == text:
            return False, f"{vec_rel} does not carry the hash as a whole token"
        vf.write_text(new, encoding="utf-8", newline="\n")
        if repin:
            digest = hashlib.sha256(vf.read_bytes()).hexdigest()
            for v in [manifest.get("vectors")] + [c.get("vectors") for c in (manifest.get("checks") or []) if isinstance(c, dict)]:
                if isinstance(v, dict) and isinstance(v.get("path"), str) and (d / v["path"]).resolve() == vf and v.get("sha256"):
                    v["sha256"] = digest
            (d / "suite.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")

        after = {label: rc._run_one(d, m, label) for label, m in units_reading_file()}
        refuted = [l for l in passing if l in after and not after[l].ok and after[l].kind == "SUITE"]
        if refuted:
            return True, f"{', '.join(refuted)} refutes with 0x{bare[:8]}… replaced by 0x{other[:8]}…"
        return False, "after substitution: " + "; ".join(
            f"{l}: {'pass' if after[l].ok else after[l].kind}" for l in passing if l in after) + \
            " — no comparison is shown to read this hash"


def pinned_by_substitution(identifier, root=None, enforced=None):
    """-> (pinned: bool, detail) over every enforced vectors file ({file: suite}) that carries the hash.
    The controls call THIS, with a synthetic root, so the path real identifiers take is the path tested."""
    root = Path(root or ROOT)
    enforced = ENFORCED if enforced is None else enforced
    bare = identifier.lower().removeprefix("0x")
    files = [f for f in enforced if _token(bare).search(f.read_text(encoding="utf-8", errors="replace"))]
    details = []
    for f in sorted(files):
        ok, why = substitution_refutes(identifier, root, str(f.relative_to(root)), enforced[f])
        if ok:
            return True, f"{f.relative_to(root)} · {why}"
        details.append(f"{f.relative_to(root)}: {why}")
    return False, "; ".join(details) or "in no enforced vectors file"


def collect():
    found = {}
    for f in tracked("*.md"):
        text = f.read_text(encoding="utf-8", errors="replace")
        for pattern, kind in ((HASH, "hash"), (ADDRESS, "address"), (BARE, "digest")):
            for raw in pattern.findall(text):
                rec = found.setdefault(raw.lower(), {"kind": kind, "files": set()})
                rec["files"].add(str(f.relative_to(ROOT)))
    return found


def file_digests(paths):
    """-> {sha256 hex: [paths]} over the given files, recomputed from their bytes now."""
    out = {}
    for p in paths:
        if p.is_file():
            out.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), []).append(str(p.relative_to(ROOT)) if ROOT in p.parents else str(p))
    return out


fails = []

# ---- negative controls: presence in a file is not enforcement (Pavlo, #81 review) ----
# 1. synthetic, always runnable: the same hash in an undeclared file must not pin; in a declared one it must
_h = "0x" + "ab" * 32
if pinned_in(_h, {"undeclared.json": ""}) or pinned_in(_h, {}):
    fails.append("control: a hash in no enforced file was counted as pinned")
if pinned_in(_h, {"declared.json": "x" + _h[2:] + "x"}) != ["declared.json"]:
    fails.append("control: a hash in an enforced file was NOT counted as pinned (the check cannot pass)")
# 2. real: a hash that appears ONLY in conformance files no running suite declares must not pin, while the old
#    presence-only rule (any .json/.txt under conformance/) would have pinned it -- so the control discriminates
_all = {f: f.read_text(encoding="utf-8", errors="replace").lower()
        for f in tracked("conformance/*") + tracked("conformance/*/*")
        if f.suffix in (".json", ".txt") and f.is_file()}
_unenforced = {f: t for f, t in _all.items() if f not in ENFORCED and f.name not in ("suite.json", "uncovered.json")}
_enforced_blob = "".join(ENFORCED_TEXT.values())
_real = next((h for t in _unenforced.values() for h in re.findall(r"[0-9a-f]{64}", t) if h not in _enforced_blob), None)
if _real is not None:
    if pinned_in_a_corpus("0x" + _real):
        fails.append(f"control: 0x{_real[:12]}... appears only in unenforced files but was counted as pinned")
    if not pinned_in("0x" + _real, _all):
        fails.append("control: the old presence-only rule would not have accepted the real control hash, so it proves nothing")
if not ENFORCED:
    fails.append("no enforced vectors files found -- the declared-and-run set is empty, so PINNED cannot hold")

# ---- substitution controls (chugarchugarr, #81 review): membership is not enforcement ----
# Synthetic suites run through the REAL runner code path (run_conformance loaded from the copy), and
# through pinned_by_substitution, the same function the real identifiers go through. The checker
# compares `expected_hash` and never reads `unused_note`; both sit in the same declared, run vectors
# file, so membership cannot tell them apart and the substitution control must.
_CMP, _NOTE = "0x" + "12" * 32, "0x" + "34" * 32


def _control_suite(root, name, implementation_output):
    d = root / "conformance" / name
    d.mkdir(parents=True)
    vec = json.dumps({"vectors": [{"expected_hash": _CMP, "unused_note": _NOTE}]}, indent=2) + "\n"
    (d / "vectors.json").write_text(vec, encoding="utf-8", newline="\n")
    (d / "check.py").write_text(
        "import json, sys\n"
        f"IMPLEMENTATION_OUTPUT = {implementation_output!r}\n"
        "v = json.load(open('vectors.json'))['vectors']\n"
        "bad = [x for x in v if x['expected_hash'] != IMPLEMENTATION_OUTPUT]\n"
        "print('FAIL' if bad else 'OK'); sys.exit(1 if bad else 0)\n", encoding="utf-8", newline="\n")
    (d / "suite.json").write_text(json.dumps({
        "profile": name.replace("-", "_"),
        "vectors": {"path": "vectors.json", "sha256": hashlib.sha256(vec.encode()).hexdigest()},
        "adapter": {"kind": "stdio", "cmd": "python3 check.py", "contract": "self_grading"},
        "runtime": {"commands": ["python3"]}}, indent=2) + "\n", encoding="utf-8", newline="\n")
    return d / "vectors.json"


with tempfile.TemporaryDirectory(prefix="pinned-control-") as _t:
    _root = Path(_t)
    (_root / "tools").mkdir()
    shutil.copy2(ROOT / "tools" / "run_conformance.py", _root / "tools" / "run_conformance.py")
    _good = _control_suite(_root, "pinned-control-v0", _CMP)                 # passes as is
    _red = _control_suite(_root, "pinned-control-red-v0", "0x" + "56" * 32)  # red before any substitution
    _ok, _why = pinned_by_substitution(_CMP, _root, {_good: "pinned-control-v0"})
    if not _ok:
        fails.append(f"control: a hash the checker compares was NOT shown pinned (the check cannot pass): {_why}")
    _ok, _why = pinned_by_substitution(_NOTE, _root, {_good: "pinned-control-v0"})
    if _ok:
        fails.append(f"control: a hash in an unused note field was counted as pinned: {_why}")
    _ok, _why = pinned_by_substitution(_CMP, _root, {_red: "pinned-control-red-v0"})
    if _ok:
        fails.append(f"control: a check that is red BEFORE substitution was counted as refuting it: {_why}")
    # the note's hash is the PREFIX of a longer compared value: a substring match pinned it through that
    # value; a whole-token match must not (babyblueviper1, #100 review)
    _pd = _root / "conformance" / "pinned-control-prefix-v0"
    _pd.mkdir(parents=True)
    _long = _NOTE + "ab" * 32
    _pvec = json.dumps({"vectors": [{"expected_sig": _long, "unused_note": _NOTE}]}, indent=2) + "\n"
    (_pd / "vectors.json").write_text(_pvec, encoding="utf-8", newline="\n")
    (_pd / "check.py").write_text(
        "import json, sys\n"
        f"IMPLEMENTATION_OUTPUT = {_long!r}\n"
        "v = json.load(open('vectors.json'))['vectors']\n"
        "bad = [x for x in v if x['expected_sig'] != IMPLEMENTATION_OUTPUT]\n"
        "print('FAIL' if bad else 'OK'); sys.exit(1 if bad else 0)\n", encoding="utf-8", newline="\n")
    (_pd / "suite.json").write_text(json.dumps({
        "profile": "pinned_control_prefix.v0",
        "vectors": {"path": "vectors.json", "sha256": hashlib.sha256(_pvec.encode()).hexdigest()},
        "adapter": {"kind": "stdio", "cmd": "python3 check.py", "contract": "self_grading"},
        "runtime": {"commands": ["python3"]}}, indent=2) + "\n", encoding="utf-8", newline="\n")
    _ok, _why = pinned_by_substitution(_NOTE, _root, {_pd / "vectors.json": "pinned-control-prefix-v0"})
    if _ok:
        fails.append(f"control: a note hash that is only the prefix of a longer compared value was counted as pinned: {_why}")
    # without the re-pin, changing the note reds the suite via DRIFT; that red must NOT count
    _ok, _why = substitution_refutes(_NOTE, _root, str(_good.relative_to(_root)), "pinned-control-v0", repin=False)
    if _ok or "DRIFT" not in _why:
        fails.append(f"control: a digest-mismatch red was counted as a refutation, or did not occur: {_why}")
    # membership alone (the previous rule) pins both, so the controls discriminate
    _texts = {"v": _good.read_text(encoding="utf-8").lower()}
    if not (pinned_in(_CMP, _texts) and pinned_in(_NOTE, _texts)):
        fails.append("control: membership no longer matches both hashes, so the substitution control proves nothing new")

# ---- FILE-digest controls (zexoverz, #81 review): a quoted file digest goes stale when the file changes ----
with tempfile.TemporaryDirectory(prefix="file-digest-control-") as _t:
    _f = Path(_t) / "vectors.json"
    _f.write_text('{"vectors": []}\n', encoding="utf-8", newline="\n")
    _quoted = hashlib.sha256(_f.read_bytes()).hexdigest()
    if _quoted not in file_digests([_f]):
        fails.append("control: a file's own sha256 was not found among file digests (the FILE account cannot hold)")
    _f.write_text('{"vectors": []}\n\n', encoding="utf-8", newline="\n")       # one added newline, as in the review
    if _quoted in file_digests([_f]):
        fails.append("control: a digest quoted before a one-newline edit still counted as the file's digest")
_md = "x `--vectors-sha256 " + "ab" * 32 + "` y 0x" + "cd" * 32 + " z " + "ef" * 64 + " w"
_bare = BARE.findall(_md)
if _bare != ["ab" * 32]:
    fails.append(f"control: BARE should read exactly the standalone digest (not the 0x hash's tail, not a 128-hex blob): {_bare}")

found = collect()
if not found:
    fails.append("no identifiers found in any tracked .md -- the sweep is broken, and a sweep that "
                 "finds nothing proves nothing")

derived = {h.lower() for h in conventions.CONVENTION_HASH.values()}
if not derived:
    fails.append("mcp/conventions.py derived no convention hashes; the DERIVED account cannot hold")

accounted = {"DERIVED": [], "PINNED": [], "OUTSIDE_CI": [], "ONCHAIN": [], "FILE": [], "EXTERNAL": []}
TRACKED_DIGESTS = file_digests(tracked("*")) if any(r["kind"] == "digest" for r in found.values()) else {}
for ident, rec in sorted(found.items()):
    where = ", ".join(sorted(rec["files"]))
    if rec["kind"] == "digest":
        h = "0x" + ident
        if h in derived or h in ONCHAIN or h in OUTSIDE_CI:
            ident, rec = h, {**rec, "kind": "hash"}          # the same 32-byte value, quoted bare
        elif ident in TRACKED_DIGESTS:
            accounted["FILE"].append((ident, "sha256 of " + ", ".join(TRACKED_DIGESTS[ident]), where))
            continue
        elif ident in EXTERNAL:
            accounted["EXTERNAL"].append((ident, EXTERNAL[ident], where))
            continue
        elif pinned_in_a_corpus(h):
            ident, rec = h, {**rec, "kind": "hash"}          # try PINNED below, through the substitution control
        else:
            fails.append(
                f"{ident} (bare digest) is quoted in {where} and is in NO account: it is not the sha256 of any "
                "file tracked here today, not a derived/pinned/declared 32-byte hash, and not declared EXTERNAL. "
                "If it is a digest of a file in this repo, that file has changed since: update the quoted digest. "
                "If it names an artifact elsewhere, declare it in EXTERNAL with where to recompute it.")
            continue
    if rec["kind"] == "hash" and ident in derived:
        # Recomputed from the descriptor, not read back from the doc that quotes it.
        resolved = conventions.resolve(ident) or conventions.resolve(
            next(h for h in conventions.CONVENTION_HASH.values() if h.lower() == ident))
        if not resolved:
            fails.append(f"{ident} matches a derived hash but resolve() returns None")
        accounted["DERIVED"].append((ident, resolved, where))
    elif ident in ONCHAIN:
        accounted["ONCHAIN"].append((ident, ONCHAIN[ident], where))
    elif ident in OUTSIDE_CI:
        path, how = OUTSIDE_CI[ident]
        f = ROOT / path
        if f not in tracked(path) or ident.removeprefix("0x") not in f.read_text(encoding="utf-8", errors="replace").lower():
            fails.append(f"{ident} is declared OUTSIDE_CI in {path}, but that tracked file no longer carries it")
        else:
            accounted["OUTSIDE_CI"].append((ident, f"{path} · {how}", where))
    else:
        # hashes only -- see the PINNED note in the docstring
        corpora = pinned_in_a_corpus(ident) if rec["kind"] == "hash" else []
        pinned, why = pinned_by_substitution(ident) if corpora else (False, "")
        if pinned:
            accounted["PINNED"].append((ident, why, where))
        elif corpora:
            fails.append(
                f"{ident} is quoted in {where} and sits in a declared, run vectors file "
                f"({', '.join(corpora)}), but the substitution control does not show any check "
                f"comparing it ({why}). Membership is not enforcement: bind it to a field a check "
                "compares, derive it, or declare it.")
        else:
            fails.append(
                f"{ident} ({rec['kind']}) is quoted in {where} and is in NO account: it is not "
                "derivable from mcp/conventions.py, not pinned in a tracked corpus (hashes only), "
                "and not declared in ONCHAIN. Either pin it, derive it, or declare it with the "
                "chain and block someone can check it against. An ADDRESS can only be declared: "
                "nothing offline can establish that an address is the right one.")

# A derived hash that a document quotes must still be the hash that derives TODAY. The inverse
# direction: every convention this repo defines should be findable in the cutover matrix, or the
# document has fallen behind the code it describes.
matrix = (ROOT / "BASIS_POINTS_CUTOVER_MATRIX.md")
if matrix.is_file():
    text = matrix.read_text(encoding="utf-8", errors="replace").lower()
    for cid, h in conventions.CONVENTION_HASH.items():
        if h.lower() not in text:
            fails.append(f"convention {cid} derives {h} but BASIS_POINTS_CUTOVER_MATRIX.md does "
                         "not quote it -- the document has fallen behind mcp/conventions.py")

if fails:
    print(f"FAIL — documented identifiers ({len(fails)})")
    for f in fails:
        print("  - " + f)
    raise SystemExit(1)

print(f"OK — {len(found)} documented identifiers, all accounted for "
      f"({len(accounted['DERIVED'])} derived, {len(accounted['PINNED'])} pinned, "
      f"{len(accounted['OUTSIDE_CI'])} declared outside CI, {len(accounted['ONCHAIN'])} declared on-chain, "
      f"{len(accounted['FILE'])} file digests, {len(accounted['EXTERNAL'])} declared external)")
print(f"  pinned means: in one of {len(ENFORCED)} vectors files a running suite declares AND replacing that exact hex "
      "token makes the declaring check refute (digest re-pinned, DRIFT not counted). It shows the check is sensitive "
      "to the value, not which field or comparison reacted. Controls passed"
      + (f" (real control: 0x{_real[:12]}..., only in unenforced files)" if _real else " (no real control available; synthetic only)"))
for account in ("DERIVED", "PINNED", "OUTSIDE_CI", "ONCHAIN", "FILE", "EXTERNAL"):
    for ident, detail, where in accounted[account]:
        print(f"  {account:8} {ident[:18]}…  {detail}")
