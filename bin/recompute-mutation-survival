#!/usr/bin/env python3
"""recompute-mutation-survival — recompute that a suite's tests are LOAD-BEARING, not decorative.

Where `recompute-repo` proves "clone @ SHA, run the tests yourself, they pass," this proves the
next thing that pass silently assumes: that those passing tests would actually FAIL if the code were
wrong. A green suite with a decorative test — one that executes the code and asserts nothing
load-bearing — is 100% line-covered and catches zero bugs. Coverage/CRAP score it as safe; only a
mutation catches it.

Method (the automated form of the house rule "prove the check can fail"): for each declared mutation
— a small semantic change to real source — apply it exactly once, run the suite, restore. A guard
mutation is KILLED only if the suite fails AND an output line IS the attributed kill token
RECOMPUTE-KILL:<nonce>:<kill_witness> (alone, or as the tail of the runner's frame), where <nonce> is
fresh for that one mutant run;
SURVIVED if the suite stays green (a fault the tests cannot see); and CRASHED if it died without the
witness, which is not a kill. Probes are informational: their survivors are the coverage backlog.

Verdict (kit-standard exit codes):
  0  verified-good  — baseline green AND every `guard` mutation was KILLED (tests are load-bearing)
  1  verified-bad   — a `guard` mutation SURVIVED (a decorative test that should catch it does not)
  1  verified-bad   — takes PRECEDENCE over 2: a SURVIVED guard is a proven refutation, and the
                      absence of a result elsewhere must not outrank it.
  2  UNVERIFIABLE   — no guard mutation in the inventory (ZERO_MUTANTS, with `reason` saying whether
                      the inventory was empty or carried probes only), baseline not green, a file the
                      suite does not observe, a guard anchor not found or applied other than exactly
                      once, a guard with no declared kill_witness, or a guard that CRASHED

Each mutant runs in a disposable copy of --dir, so the bytes written are the bytes executed: no
bytecode, build or runner cache can carry from one mutant to the next, and the suite tree is never
written to. A --test-cmd must therefore be self-contained within --dir.

The run is itself recomputable: --out writes a MutationRun artifact (each mutation + verdict, plus
the commit --dir was at and whether the tree was dirty) that anyone can re-derive by re-running
against the same ref. Outside a git tree ref is null and the artifact says so. Stdlib only.

Usage:
  bin/recompute-mutation-survival --dir <repo> --test-cmd "<cmd>" --mutations <mutations.json> [--out run.json]

mutations.json: [ { "file", "find", "replace", "class", "label", "kill_witness", "must" }, ... ]
  file    path relative to --dir
  find    exact substring that must occur EXACTLY ONCE in the current source (zero => not_applied,
          more than one => ambiguous_application; both UNVERIFIABLE for a guard)
  kill_witness  REQUIRED on a guard, one line — names the intended assertion. A failure counts as a
          KILL only if some output line is exactly RECOMPUTE-KILL:<nonce>:<kill_witness>, or ENDS with
          it right after a space or tab (the runner's frame: "AssertionError: ", pytest's
          "E       AssertionError: ", unittest's "... : "), with <nonce> read from the RECOMPUTE_KILL_NONCE env var
          of THAT run (the intended assertion emits it in its message). A substring is not enough:
          a token for a longer witness, a token inside a log line, or one split across stdout and
          stderr is not this witness's token. The witness text alone is not enough either: an
          unrelated exception can print it too. Without it a mutant that merely crashed, failed to import or
          misused the harness would be scored as caught: a non-zero exit shows the harness stopped,
          not that anything observed the fault. No inference from exit code or output shape.
  replace the mutated substring
  class   "guard" (must be KILLED, gates the verdict) | "probe" (informational only)
  must    optional — the specification obligation this mutant guards (e.g. an ERC MUST). When a
          mutation set maps every normative MUST to a guard mutant, a green run means the spec's
          obligations are demonstrably load-bearing in the implementation, not merely declared: the
          gate becomes a conformance property of the specification itself, not just of the code.
"""
import sys, os, json, argparse, subprocess, hashlib, shutil, tempfile, secrets

# EXECUTION FRESHNESS. A mutant is only evidence if the bytes written are the bytes that ran. They
# are not, by default: CPython validates timestamp .pyc files on (source mtime seconds, source
# size), so two same-length mutants written inside one second reuse the first one's bytecode — the
# second runs code it did not write, and a genuine SURVIVED is reported as KILLED, turning a
# coverage gap into a pass. (zexoverz, 2026-10-12, reproduced with controls before this change.)
#
# Bumping the mtime per write fixes that one path. It does not fix the others: a PEP 552
# unchecked-hash .pyc is never revalidated against the source at all, and any non-Python cache a
# --test-cmd touches is outside the mechanism entirely. So the guarantee is structural instead of
# enumerated — every run gets a throwaway copy of the suite, and nothing can outlive one mutant.
# This also removes the restore path, i.e. "the tool died and left the tree mutated".
# ONLY caches keyed on source identity — the things that can go stale. Dependency trees
# (node_modules, .venv, .tox) are deliberately NOT excluded: they are what a --test-cmd needs to run
# at all, and stripping them turns every mutant into a CRASHED import error. That errs loud rather
# than silent, but it is still wrong. A build-output directory cannot be classified generically, so
# a suite that keeps mutable build output inside --dir must clear it in its own --test-cmd; this
# tool guarantees freshness of the SOURCE it wrote, which is the obligation in the spec.
_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo",
                                 ".pytest_cache", ".mypy_cache", ".ruff_cache")

class Workspace:
    """A disposable copy of the suite. Pre-existing caches are excluded rather than inherited:
    copytree preserves mtimes, so copying a stale __pycache__ would carry the staleness in."""
    def __init__(self, src): self.src = src
    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix="mutation-survival-")
        self.dir = os.path.join(self.tmp, "work")
        shutil.copytree(self.src, self.dir, ignore=_IGNORE)
        return self.dir
    def __exit__(self, *exc):
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False

def run(cmd, cwd, nonce=None):
    """-> (returncode, combined output). The output is REQUIRED: an exit code alone cannot tell a
    semantic refutation from an execution failure, and treating the two alike is what made this
    tool accept an unobserved death as proof (zexoverz, bin/...:73, 2026-08-26; independently
    rediscovered by pipavlo82, 2026-10-09)."""
    env = dict(os.environ)
    if nonce is not None:
        env["RECOMPUTE_KILL_NONCE"] = nonce
    else:
        env.pop("RECOMPUTE_KILL_NONCE", None)   # never inherit a caller's nonce
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, env=env)
    # STREAM SEPARATOR. The kill token is matched per output LINE, so the two streams must not run
    # together: stdout ending mid-token plus stderr carrying the rest joined into one exact token
    # line nobody printed. (chugarchugarr, #99 follow-up, 2026-12-04.)
    return r.returncode, (r.stdout or "") + "\n" + (r.stderr or "")

KILL_FRAME_SEPS = (" ", "\t")

def attributed_kill(out, token):
    """True iff some output line IS the token, or ENDS with it right after a space or tab. The token
    must be the whole tail of a record, never a substring: the token of a longer witness
    (`...:odd-rejected-strict` for `odd-rejected`), a token with trailing text, a token glued to a
    preceding word and one split across stdout and stderr all stay unattributed. (chugarchugarr, #99
    follow-up, 2026-12-04.) The tail form is what the runners actually print for `assert cond, token`:
    plain Python `AssertionError: <token>`, pytest `E       AssertionError: <token>` and
    `FAILED t.py::f - AssertionError: <token>`, unittest `AssertionError: True is not false : <token>`.
    An exact-frame list only matched the first, so a real attributed kill under pytest or a unittest
    assert* scored CRASHED and the run UNVERIFIABLE. (babyblueviper1, #99 review at 3866514.)"""
    for line in out.split("\n"):
        line = line.rstrip("\r")
        if line == token or (line.endswith(token) and line[:-len(token)][-1:] in KILL_FRAME_SEPS):
            return True
    return False

def source_ref(d):
    """-> (commit, dirty) for the git tree --dir sits in, or (None, None) outside one. `dir` is a path
    on one machine; the commit is what lets anyone else re-derive the run, which is what bin/recompute-repo
    pins with rev-parse HEAD. dirty says whether that commit actually names the bytes that were mutated.
    Read BEFORE any mutation is applied. (zexoverz, #17 review, :97)"""
    def git(*args):
        return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True)
    try:
        head = git("rev-parse", "HEAD")
        if head.returncode != 0:
            return None, None
        status = git("status", "--porcelain", "--", ".")
        return head.stdout.strip(), (bool(status.stdout.strip()) if status.returncode == 0 else None)
    except OSError:
        return None, None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--test-cmd", required=True)
    ap.add_argument("--mutations", required=True)
    ap.add_argument("--out")
    a = ap.parse_args()

    a.ref, a.dirty = source_ref(a.dir)
    muts = json.loads(open(a.mutations).read())

    # An empty inventory certifies nothing: with no mutants "no guard survived" is vacuous, and this
    # returned verified-good / exit 0 — absence of evidence certifying coverage, the same class #65
    # closed for the harnesses. The guard lives HERE, at the tool boundary, because #66 discovers
    # suites by `mutation_check.py` and this suite has none, so it is invisible to that sweep by
    # construction. Token kept identical to #65 so the vocabulary stays one. (zexoverz, 2026-10-12.)
    # Only a `guard` gates the verdict, so an inventory with no guard certifies nothing — exactly as
    # an empty one does not. The first cut of this guard tested `not muts`, which an all-probe
    # inventory walks straight past: a decorative test plus a surviving probe returned verified-good
    # and exit 0. (zexoverz, 2026-10-13.) One status, with a `reason` beside it that says which cause
    # fired, because a marker reachable from two causes with nothing distinguishing them is the
    # collapse tools/check_collapsed_states.py exists to catch.
    guards = [m for m in muts if m.get("class") == "guard"]
    if not guards:
        reason = "empty_inventory" if not muts else "no_guard_mutations"
        print(json.dumps({"status": "ZERO_MUTANTS", "reason": reason,
                          "total": len(muts), "guards": 0}))
        print(f"UNVERIFIABLE: {reason} — no guard mutation gates this run, so nothing is certified")
        _write(a, {"status": "ZERO_MUTANTS", "reason": reason, "total": len(muts), "guards": 0,
                   "results": [], "verdict": "UNVERIFIABLE"})
        sys.exit(2)

    # baseline MUST be green — a red baseline can't tell a kill from a pre-existing failure
    with Workspace(a.dir) as w:
        base_rc, base_out = run(a.test_cmd, w, secrets.token_hex(16))
    if base_rc != 0:
        print("UNVERIFIABLE: baseline suite is not green (exit != 0) — cannot distinguish kills")
        _write(a, {"status": "BASELINE_NOT_GREEN", "results": [], "verdict": "UNVERIFIABLE"})
        sys.exit(2)

    # OBSERVATION CONTROL. A mutation result only means something if the suite READS the file. If it
    # does not — the classic case is a test that imports a vendored copy — then the mutant survives
    # trivially and the tool reports SURVIVED, i.e. "a fault the suite cannot see", which is a claim
    # about the suite's ASSERTIONS. The real finding is that the suite never loaded the file at all.
    # Per-run isolation cannot catch this: the copy travels with the workspace. (zexoverz, 2026-10-13.)
    #
    # So, once per file, in its own throwaway copy: destroy the file and run the suite. Destroyed and
    # the suite goes RED => the suite observes it, grade normally. Destroyed and the suite stays GREEN
    # => it never observes it, and every mutation on that file is UNVERIFIABLE/not_observed rather
    # than a coverage claim the evidence does not support.
    #
    # The payload is NUL bytes, which are invalid in Python source, JSON and Solidity alike, so the
    # control does not quietly assume the target is Python.
    #
    # METADATA-PRESERVING. The payload has the file's exact byte length and the file keeps its
    # original mtime, so only a suite that reads the CONTENT can go red. With a fixed-length payload
    # a test that merely stat()s the file (a size or mtime preflight) went red, the file counted as
    # "observed", and a mutant on a file whose code never ran was graded SURVIVED, a false coverage
    # gap claim. (chugarchugarr, #70 review, 2026-12-03.) This is safe against a stale .pyc only
    # because every control runs in a fresh Workspace with caches excluded: no bytecode exists to be
    # revalidated on (mtime, size). Residual, stated not hidden: a suite that hashes the file
    # without executing it still reads as observed; binding observation to execution of the exact
    # mutated subject needs an adapter (coverage/tracing), which this stdlib tool does not have.
    observed = {}
    for rel in dict.fromkeys(m["file"] for m in muts):
        target = os.path.join(a.dir, rel)
        if not os.path.exists(target):
            continue                      # "file not found" is already its own UNVERIFIABLE below
        with Workspace(a.dir) as w:
            wp = os.path.join(w, rel)
            st = os.stat(wp)
            if st.st_size == 0:
                continue                  # nothing to destroy; no `find` can match an empty file
            open(wp, "wb").write(b"\x00" * st.st_size)
            os.utime(wp, ns=(st.st_atime_ns, st.st_mtime_ns))
            rc_obs, _ = run(a.test_cmd, w, secrets.token_hex(16))
        observed[rel] = rc_obs != 0
        if not observed[rel]:
            print(f"NOT OBSERVED: {rel} — the suite stays green with this file destroyed, "
                  "so it never reads it and no mutation on it can be graded")

    results = []
    unverifiable = False
    guard_survived = False
    for m in muts:
        full = os.path.join(a.dir, m["file"])
        try:
            src = open(full, encoding="utf-8").read()
        except OSError:
            results.append({**_lbl(m), "verdict": "UNVERIFIABLE", "reason": "file not found"})
            if m.get("class") == "guard": unverifiable = True
            continue
        if observed.get(m["file"]) is False:
            results.append({**_lbl(m), "verdict": "UNVERIFIABLE", "reason": "not_observed"})
            if m.get("class") == "guard": unverifiable = True
            continue

        # PRECONDITION 1 — applied EXACTLY ONCE. Presence is not application: testing with `in`
        # and applying with replace(..., 1) silently mutates the first occurrence, which may not be
        # the site `must` refers to. (zexoverz, :67)
        hits = src.count(m["find"])
        if hits != 1:
            reason = "not_applied" if hits == 0 else f"ambiguous_application ({hits} occurrences)"
            results.append({**_lbl(m), "verdict": "UNVERIFIABLE", "reason": reason})
            if m.get("class") == "guard": unverifiable = True
            continue

        # PRECONDITION 2 — a guard MUST declare how its refutation is recognised. No inference from
        # the exit code or the output shape: the same discipline run_conformance applies to
        # adapter.contract. Without this the relation degrades to "any non-zero exit is a kill".
        witness = m.get("kill_witness")
        if m.get("class") == "guard" and not witness:
            results.append({**_lbl(m), "verdict": "UNVERIFIABLE", "reason": "no kill_witness declared"})
            unverifiable = True
            continue
        # The token is matched as one whole output line, so a witness that spans lines can never be
        # carried by a single record: it could only be "matched" by a looser relation than the one stated.
        if witness and ("\n" in witness or "\r" in witness):
            results.append({**_lbl(m), "verdict": "UNVERIFIABLE",
                            "reason": "kill_witness spans more than one line, so no single output line can carry its token"})
            if m.get("class") == "guard": unverifiable = True
            continue
        # A witness already present in the GREEN baseline proves nothing when it reappears.
        if witness and witness in base_out:
            results.append({**_lbl(m), "verdict": "UNVERIFIABLE",
                            "reason": f"kill_witness {witness!r} is present in the green baseline"})
            if m.get("class") == "guard": unverifiable = True
            continue

        nonce = secrets.token_hex(16)      # fresh per mutant run: no other run can carry it
        with Workspace(a.dir) as w:
            open(os.path.join(w, m["file"]), "w", encoding="utf-8").write(
                src.replace(m["find"], m["replace"], 1))
            rc, out = run(a.test_cmd, w, nonce)   # the real tree is never written to, so no restore

        # THE KILL RELATION. A kill requires a load-bearing semantic witness to have refuted the
        # mutant. A non-zero exit on its own is only evidence that the harness stopped, which a
        # crash, an import error or a usage error all satisfy without any assertion observing
        # anything. CRASHED is therefore its own class and is NOT a kill.
        #
        # ATTRIBUTION. The witness TEXT appearing in the output is not enough either: an unrelated
        # exception whose message happens to contain it produced KILLED / verified-good, exit 0, a
        # false certification. (chugarchugarr, #17 review, 2026-12-03; reproduced independently.)
        # So the kill must carry this run's nonce: only code that read RECOMPUTE_KILL_NONCE in THIS
        # mutant run can emit the token. That is RUN attribution. Attribution to the intended
        # assertion rests on the suite emitting the token only from that assertion, which is the
        # suite author's declaration, not something output can prove. (pipavlo82, #99 review.)
        # Unattributed witness text stays CRASHED. And the token must be a whole output line (see
        # attributed_kill): a substring of a longer line is not this witness's token.
        token = f"RECOMPUTE-KILL:{nonce}:{witness}" if witness else None
        if rc == 0:
            verdict, reason = "SURVIVED", None
        elif token and attributed_kill(out, token):
            verdict, reason = "KILLED", None
        elif witness and witness in out:
            verdict = "CRASHED"
            reason = (f"exit {rc}: kill_witness {witness!r} appeared, but no output line is this run's "
                      "attributed kill token, so no assertion is shown to have refuted the mutant")
        else:
            verdict = "CRASHED"
            reason = (f"exit {rc} without the declared kill_witness {witness!r} — "
                      "the mutant died unobserved, which is not a kill")
        row = {**_lbl(m), "verdict": verdict,
               "mutation_sha256": mutation_sha256(m)}
        if reason: row["reason"] = reason
        results.append(row)
        if m.get("class") == "guard":
            if verdict == "SURVIVED": guard_survived = True
            elif verdict == "CRASHED": unverifiable = True

    killed  = sum(1 for r in results if r["verdict"] == "KILLED")
    surv    = sum(1 for r in results if r["verdict"] == "SURVIVED")
    crashed = sum(1 for r in results if r["verdict"] == "CRASHED")
    print(f"{'mutation':44} {'class':7} {'verdict':9} guards")
    print("-" * 78)
    for r in results:
        print(f"{r['label'][:44]:44} {r['class']:7} {r['verdict']:9} {r.get('must','')}")
    print("-" * 78)
    print(f"killed {killed} / survived {surv} / crashed {crashed} / applied {len(results)}")

    # PRECEDENCE: a SURVIVED guard is a PROVEN coverage gap. An UNVERIFIABLE row elsewhere is the
    # absence of a result, and absence must not outrank evidence — reporting UNVERIFIABLE here hid a
    # refutation the run had already established, and the survivor was printed below while the exit
    # code said "could not tell". (zexoverz, 2026-10-13.) The UNVERIFIABLE rows stay in the artifact.
    verdict = "verified-bad" if guard_survived else ("UNVERIFIABLE" if unverifiable else "verified-good")
    print(f"VERDICT: {verdict}")
    print("REF: " + (f"{a.ref}{' (dirty: the commit does not name these bytes)' if a.dirty else ''}"
                     if a.ref else "none (not a git tree: nobody else can re-derive this run)"))
    survivors = [r["label"] for r in results if r["verdict"] == "SURVIVED"]
    if survivors:
        print("SURVIVORS (coverage gaps — a fault the suite cannot see): " + ", ".join(survivors))

    _write(a, {"results": results, "verdict": verdict})

    sys.exit(1 if guard_survived else (2 if unverifiable else 0))

def _write(a, body):
    if not a.out:
        return
    art = {"schema": "recompute-kit.mutation-survival.v0", "dir": a.dir, "test_cmd": a.test_cmd,
           "ref": a.ref, "dirty": a.dirty,
           "mutations_sha256": hashlib.sha256(open(a.mutations, "rb").read()).hexdigest(), **body}
    open(a.out, "w").write(json.dumps(art, indent=2, sort_keys=True) + "\n")

def mutation_sha256(m):
    """Lowercase hex sha256 over the UTF-8 bytes of the key-sorted JSON object {file, find, replace}
    serialized with separators ", " and ": " and ASCII escaping (ensure_ascii=True), no indentation,
    BOM or trailing newline. The spec states the escaping byte for byte.

    This is the encoding runs at 658c6b1 already emitted, so it stays the v0 rule: a compact encoding
    under the same schema id reproduced 0 of the 42 emitted rows, and a reader could not tell which
    rule produced a row without the producing commit. (pipavlo82 and babyblueviper1, #99 review.)
    A different encoding needs a new schema id."""
    pre = json.dumps({k: m.get(k) for k in ("file", "find", "replace")},
                     sort_keys=True, separators=(", ", ": "), ensure_ascii=True)
    return hashlib.sha256(pre.encode("utf-8")).hexdigest()

def _lbl(m):
    return {"label": m.get("label", f"{m['file']}: {m['find'][:30]}"),
            "class": m.get("class", "probe"), "must": m.get("must", "")}

if __name__ == "__main__":
    main()
