#!/usr/bin/env python3
# SPDX-License-Identifier: CC0-1.0
"""recompute_repo's test_cmd allowlist (mcp/server.py, PR #88).

Runs without the mcp package and without network: the allowlist's constants and functions are taken out
of mcp/server.py with ast (the rest of the server needs starlette and other packages), and the
clone-host DNS check is replaced, so only the test_cmd rules are exercised.

The regression cases exercise the accepted argument grammar and its refusal boundaries.
"""
import ast, pathlib, re, sys, types

ROOT = pathlib.Path(__file__).resolve().parent.parent
src = (ROOT / "mcp" / "server.py").read_text()
CONST = re.compile(r"^_[A-Z][A-Z0-9_]*$")
FUNCS = {"_host_is_internal", "_check_repo_args", "_test_cmd_problem"}
body = ast.parse(src).body
# the allowlist block: from `import socket, ipaddress` to the recompute_repo tool
start = next(n.lineno for n in body if isinstance(n, ast.Import) and any(a.name == "socket" for a in n.names))
end = next(n.lineno for n in body if isinstance(n, ast.FunctionDef) and n.name == "recompute_repo")
keep = []
for n in body:
    if not (start <= n.lineno < end): continue
    if isinstance(n, ast.Assign) and all(isinstance(t, ast.Name) and CONST.match(t.id) for t in n.targets):
        keep.append(n)
    elif isinstance(n, ast.FunctionDef) and n.name in FUNCS:
        n.decorator_list = []; keep.append(n)
import socket, ipaddress
ns = {"re": re, "socket": socket, "ipaddress": ipaddress}
exec(compile(ast.Module(keep, []), "mcp/server.py (allowlist)", "exec"), ns)
ns["_host_is_internal"] = lambda host: False   # no DNS in this test; the host rule is not under test
server = types.SimpleNamespace(_check_repo_args=ns["_check_repo_args"])

URL, REF = "https://github.com/example/repo", "main"
REFUSE = [
    # Fede's counterexamples
    "pytest -qp evil", "pytest -qpevil", "make test -sf other.mk",
    # the single-letter and glued forms stay refused
    "pytest -p evil", "pytest -pevil", "make test -f other.mk", "python -m pytest -c other.ini",
    "pytest -o addopts=-pevil", "python3 -m pytest -xo addopts=x",
    # make: change directory, include path, eval
    "make test -C ..", "make test -I ..", "make test -E x", "make test --eval=x",
    # node: require, eval, print, import, loader
    "node --test -r ./x.js", "node --test -e 1", "node --test -pe 1", "node --test --import=./x.mjs",
    "node --test --loader ./x.mjs", "node --test --require=./x.js",
    # package managers and runners that take a config or another directory
    "npm test --script-shell=x", "npm test --prefix ..", "yarn test --cwd ..", "bun test --preload ./x.ts",
    "bun test -r ./x.ts", "cargo test --config x", "cargo test -Zunstable-options", "cargo test --manifest-path ../Cargo.toml",
    "forge test --root ..", "forge test --config-path x.toml", "npx hardhat test --config x.js",
    # Go: program and toolchain selection are outside the accepted grammar
    "go test -exec=x", "go test -exec x", "go test --exec=x", "go test -toolexec x", "go test -toolexec=x",
    # environment / make variable overrides
    "make test SHELL=/bin/sh", "go test CGO_ENABLED=1",
    # Fede's long-option counterexamples on 5fa2589: config files, paths outside the checkout
    "pytest --config-file x", "pytest --config-file=x", "pytest --basetemp=/some/dir", "pytest --rootdir ..",
    "npm test --userconfig ./x", "npm test --globalconfig=x", "cargo test --target-dir /tmp",
    # same class: report, log and cache paths written wherever they point
    "pytest --junitxml=/tmp/x.xml", "pytest --log-file /tmp/x", "pytest --confcutdir ..",
    "forge test --out /tmp/out", "forge test --cache-path /tmp/c",
    # Fede on dea8378: three more paths written wherever they point, plus two of the same class
    "npm test --cache=/tmp/x", "npm test --cache /tmp/x", "pnpm test --store-dir /tmp/x",
    "pnpm test --store-dir=/tmp/x", "pytest --report-log=/tmp/x", "pytest --report-log /tmp/x",
    "yarn test --cache-folder /tmp/x", "pnpm test --virtual-store-dir=/tmp/x",
]
ALLOW = [
    "forge test", "forge test -vvv", "forge test --match-test test_verify",
    "go test ./...", "go test -run TestX -count=1 -cover -race ./...", "go test -v -timeout=60s ./pkg/...",
    "pytest", "pytest -q", "pytest -x -k name", "python3 -m pytest -q tests/",
    "make test", "make test -j4", "make test -k",
    "cargo test", "cargo test -p mycrate", "cargo test --workspace --lib",
    "node --test", "node --test test/", "npm test", "bun test", "npx hardhat test",
]

# Synthetic arguments exercise the parser only. No runners or files are invoked.
for runner in ns["_TEST_SCHEMAS"]:
    REFUSE.extend([
        f"{runner} --unknown-option",
        f"{runner} --unknown-option=value",
        f"{runner} -- example",
        f"{runner} /example",
        f"{runner} ./tests/../example",
    ])

REFUSE.extend([
    "go test -run", "go test -run=", "go test -run -v",
    "go test -count not-a-number", "go test -timeout=0s",
    "go test -v=false", "go test --count=1",
    "pytest -k", "pytest -m -q", "pytest -qv",
    "forge test --match-test", "cargo test -p --lib",
    "make test second-target", "npm test example", "bun test example",
    "npx hardhat test example", "node --test file.js=example",
    "pytest tests/test_unit.py; echo",
])
ALLOW.extend([
    "go test -run=TestX -count 1 -timeout 60s -short ./pkg",
    "pytest -qq tests/test_unit.py::TestSuite::test_case",
    "python -m pytest -m=unit",
    "forge test --match-contract=VerifierTest",
    "cargo test --package mycrate --test smoke --locked",
    "npm run test", "pnpm test", "yarn test",
    "node --test ./test/check.test.js",
])

fails = 0
def check(name, ok):
    global fails; fails += not ok; print(f"{'ok  ' if ok else 'FAIL'} {name}")

for cmd in REFUSE:
    p = server._check_repo_args(URL, REF, cmd)
    check(f"refused: {cmd!r}" + ("" if p else "  (was allowed)"), p is not None)
for cmd in ALLOW:
    p = server._check_repo_args(URL, REF, cmd)
    check(f"allowed: {cmd!r}" + (f"  (refused: {p})" if p else ""), p is None)
repo_tool = next(n for n in body if isinstance(n, ast.FunctionDef) and n.name == "recompute_repo")
check("recompute_repo has no MCP registration decorator", not repo_tool.decorator_list)
print(f"{'FAIL' if fails else 'OK'}: {fails} failing check(s)")
sys.exit(1 if fails else 0)
