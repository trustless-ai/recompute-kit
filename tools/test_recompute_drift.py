#!/usr/bin/env python3
"""bin/recompute-drift: each state must be able to happen, for the right reason, and UNREACHABLE must never read as UNCHANGED.

Offline: a local HTTP server and a local git repository stand in for upstream, so every state is produced on demand.
  url + sha256      unchanged, changed (one byte), HTTP 404 and connection refused (both UNREACHABLE)
  url + regex       unchanged, changed value, pattern gone (CHANGED: pattern_missing, not unreachable)
  git-ref           unchanged, changed after a new commit, lightweight and annotated tags, unknown ref and missing repo
                    (both UNREACHABLE)
  exit codes        0 all unchanged, 1 any changed, 2 unreachable but nothing changed, 64 malformed pins
  report            every pin is in the report whatever the exit code; an earlier report never survives a failed run
"""
import hashlib, http.server, json, os, socket, subprocess, sys, tempfile, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "bin" / "recompute-drift"
failures = []

def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f" — {detail}"))
    if not cond: failures.append(name)

def run(pins, tmp, name="pins.json"):
    pf, rep = tmp / name, tmp / "report.json"
    pf.write_text(json.dumps(pins) if not isinstance(pins, str) else pins)
    r = subprocess.run([sys.executable, str(TOOL), str(pf), "--json", str(rep), "--timeout", "5"], capture_output=True, text=True)
    try: report = json.loads(rep.read_text())
    except Exception: report = {}
    return r.returncode, report, r.stdout + r.stderr

def state(report, name):
    return next((p["state"] for p in report.get("pins", []) if p["name"] == name), None)

def sha(b): return hashlib.sha256(b).hexdigest()

def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()

with tempfile.TemporaryDirectory() as d:
    t = Path(d); www = t / "www"; www.mkdir()
    (www / "params.lean").write_text("def n : Nat := 32\ndef w : Nat := 16\n")
    (www / "data.bin").write_bytes(b"pinned bytes v1")
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(www), **k)
    http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler); port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    s = socket.socket(); s.bind(("127.0.0.1", 0)); dead = s.getsockname()[1]; s.close()   # a port nobody listens on

    repo = t / "upstream"; repo.mkdir(); git("init", "-q", "-b", "main", cwd=repo)
    (repo / "f").write_text("1"); git("add", "f", cwd=repo); git("commit", "-qm", "one", cwd=repo); c1 = git("rev-parse", "HEAD", cwd=repo)

    good = [
        {"name": "file", "kind": "url", "url": f"{base}/data.bin", "expect_sha256": sha(b"pinned bytes v1")},
        {"name": "param-w", "kind": "url", "url": f"{base}/params.lean", "regex": r"def w : Nat := (\d+)", "expect": "16"},
        {"name": "branch", "kind": "git-ref", "repo": str(repo), "ref": "main", "expect": c1},
    ]
    code, rep, out = run(good, t)
    check("all pins as upstream: UNCHANGED, exit 0", code == 0 and rep.get("verdict") == "UNCHANGED" and rep["counts"]["UNCHANGED"] == 3, f"exit {code} {out}")

    # CHANGED, one kind at a time
    (www / "data.bin").write_bytes(b"pinned bytes v2")
    code, rep, _ = run(good, t)
    check("one byte changed in a pinned file: CHANGED, exit 1", code == 1 and state(rep, "file") == "CHANGED" and state(rep, "param-w") == "UNCHANGED")
    (www / "data.bin").write_bytes(b"pinned bytes v1")
    (www / "params.lean").write_text("def n : Nat := 32\ndef w : Nat := 4\n")
    code, rep, _ = run(good, t)
    p = next(x for x in rep["pins"] if x["name"] == "param-w")
    check("a pinned value changed (16 -> 4): CHANGED with both values", code == 1 and p["state"] == "CHANGED" and p["expected"] == "16" and p["current"] == "4", str(p))
    (www / "params.lean").write_text("def n : Nat := 32\n-- w moved elsewhere\n")
    code, rep, _ = run(good, t)
    p = next(x for x in rep["pins"] if x["name"] == "param-w")
    check("the pinned pattern is gone: CHANGED (pattern_missing), not UNREACHABLE", p["state"] == "CHANGED" and "pattern_missing" in p["reason"], str(p))
    (www / "params.lean").write_text("def n : Nat := 32\ndef w : Nat := 16\n")
    (repo / "f").write_text("2"); git("commit", "-qam", "two", cwd=repo)
    code, rep, _ = run(good, t)
    p = next(x for x in rep["pins"] if x["name"] == "branch")
    check("a new commit on the pinned branch: CHANGED, current commit reported", code == 1 and p["state"] == "CHANGED" and p["current"] == git("rev-parse", "HEAD", cwd=repo), str(p))
    git("reset", "-q", "--hard", c1, cwd=repo)

    # Tags (review on #114): a lightweight and an annotated tag on the pinned commit are both UNCHANGED, by short and full
    # name; the annotated one is compared by the commit it points to, not by the tag object.
    git("tag", "light", c1, cwd=repo); git("tag", "-a", "-m", "release", "release", c1, cwd=repo)
    tags = [{"name": n, "kind": "git-ref", "repo": str(repo), "ref": r, "expect": c1}
            for n, r in [("light", "light"), ("light-full", "refs/tags/light"), ("annotated", "release"), ("annotated-full", "refs/tags/release")]]
    code, rep, out = run(tags, t)
    check("lightweight and annotated tags on the pinned commit, short and full names: all UNCHANGED",
          code == 0 and all(state(rep, x["name"]) == "UNCHANGED" for x in tags), f"exit {code} {[(p['name'], p['state'], p.get('current')) for p in rep.get('pins', [])]}")
    git("tag", "-d", "release", cwd=repo); (repo / "f").write_text("3"); git("commit", "-qam", "three", cwd=repo)
    git("tag", "-a", "-m", "release", "release", "HEAD", cwd=repo)
    code, rep, _ = run(tags[2:], t)
    p = next(x for x in rep["pins"] if x["name"] == "annotated")
    check("an annotated tag moved to a new commit: CHANGED, the new commit reported (not the tag object)",
          code == 1 and p["state"] == "CHANGED" and p["current"] == git("rev-parse", "HEAD", cwd=repo), str(p))
    git("tag", "-d", "release", "light", cwd=repo); git("reset", "-q", "--hard", c1, cwd=repo)

    # A short name held by a branch and a tag (review on #114): when they point at different commits the short name is
    # ambiguous for both tag types; the qualified names still resolve. When they agree, the short name is fine.
    (repo / "f").write_text("4"); git("commit", "-qam", "four", cwd=repo); c4 = git("rev-parse", "HEAD", cwd=repo)
    amb = [{"name": n, "kind": "git-ref", "repo": str(repo), "ref": r, "expect": c1}
           for n, r in [("short", "main"), ("heads", "refs/heads/main"), ("tags", "refs/tags/main")]]
    for kind, args in [("lightweight", ["main", c1]), ("annotated", ["-a", "-m", "m", "main", c1])]:
        git("tag", *args, cwd=repo)
        code, rep, _ = run(amb, t)
        got = [state(rep, x["name"]) for x in amb]
        short = next((x for x in rep.get("pins", []) if x["name"] == "short"), {})
        check(f"branch and {kind} tag share a name at different commits: short name UNREACHABLE (ambiguous), heads CHANGED, tags UNCHANGED",
              got == ["UNREACHABLE", "CHANGED", "UNCHANGED"] and "ambiguous" in short.get("reason", ""), f"{got} {short.get('reason')}")
        git("tag", "-d", "main", cwd=repo)
    git("tag", "-a", "-m", "m", "main", c4, cwd=repo)
    code, rep, _ = run([dict(amb[0], expect=c4)], t)
    check("branch and tag share a name at the same commit: short name UNCHANGED", state(rep, "short") == "UNCHANGED", str(rep.get("pins")))
    git("tag", "-d", "main", cwd=repo); git("reset", "-q", "--hard", c1, cwd=repo)

    # UNREACHABLE: never UNCHANGED, and its own exit code when nothing changed
    bad = good + [
        {"name": "404", "kind": "url", "url": f"{base}/gone.bin", "expect_sha256": sha(b"x")},
        {"name": "refused", "kind": "url", "url": f"http://127.0.0.1:{dead}/x", "expect_sha256": sha(b"x")},
        {"name": "no-such-ref", "kind": "git-ref", "repo": str(repo), "ref": "release-9", "expect": c1},
        {"name": "no-such-repo", "kind": "git-ref", "repo": str(t / "nowhere"), "ref": "main", "expect": c1},
    ]
    code, rep, out = run(bad, t)
    unreach = [x["name"] for x in rep.get("pins", []) if x["state"] == "UNREACHABLE"]
    check("404, refused, unknown ref, missing repo: each UNREACHABLE", sorted(unreach) == ["404", "no-such-ref", "no-such-repo", "refused"], str(unreach))
    check("unreachable with nothing changed: exit 2, verdict UNREACHABLE (never UNCHANGED)", code == 2 and rep.get("verdict") == "UNREACHABLE", f"exit {code}")
    check("every pin is still reported", len(rep.get("pins", [])) == 7)
    (www / "data.bin").write_bytes(b"changed")
    code, rep, _ = run(bad, t)
    check("changed and unreachable together: exit 1 (a determinate change), unreachable still listed", code == 1 and rep["counts"]["UNREACHABLE"] == 4 and rep["counts"]["CHANGED"] == 1, f"exit {code} {rep.get('counts')}")

    # malformed pins: usage error (64), and the earlier report does not survive
    for name, pins in [("not a list", "{}"), ("short commit", [{"name": "x", "kind": "git-ref", "repo": "r", "ref": "main", "expect": "abc"}]),
                       ("both sha and regex", [{"name": "x", "kind": "url", "url": "u", "expect_sha256": "0" * 64, "regex": "(a)", "expect": "a"}]),
                       ("duplicate names", [good[0], good[0]])]:
        code, rep, _ = run(pins, t)
        check(f"malformed pins ({name}): exit 64, the earlier report replaced", code == 64 and rep.get("verdict") == "usage error", f"exit {code} {rep.get('verdict')}")
    srv.shutdown()

if failures:
    print(f"{len(failures)} check(s) failed"); sys.exit(1)
print("all checks passed")
