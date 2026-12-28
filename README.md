# recompute-kit

**Don't trust — recompute.** A toolchain for verifying others' work the way it should be
verified: re-derived yourself from the primary artifact, pinned to an exact reference, with the
evidence attached. Every answer is **tri-state** — `verified-good` / `verified-bad` /
`UNVERIFIABLE` — because *"couldn't check"* is its own verdict, never a silent pass.

The method is in **[RECOMPUTE.md](./RECOMPUTE.md)** — read that first; it's the point. Everything
below is that doctrine made callable, by hand (`bin/`) or by an agent (the MCP server).

## Architecture

```mermaid
flowchart TB
    AGENT["agent · mesh node · reviewer<br/>(a claim that needs checking)"]

    subgraph KIT["recompute-kit"]
        direction TB
        MCP["MCP server · mcp/server.py<br/>9 tools · host-side, off-chat · :7079"]
        subgraph L2["recipe layer · recompute-step"]
            REC["ERC-specific recipes<br/>one named step, composed from primitives"]
            CONF["conformance vectors<br/>public inputs to expected verdict"]
        end
        subgraph L1["primitives · bin/"]
            PRIM["7 recompute verbs<br/>repo · claim · ci · onchain<br/>commitment · storage-proof · receipt-proof"]
        end
        MCP --> L2
        MCP --> L1
        REC -->|composes| PRIM
        CONF -.gates.-> REC
    end

    subgraph SRC["primary artifacts — the only thing trusted"]
        direction LR
        CHAIN["JSON-RPC<br/>cast · eth_getProof · eth_getBlockReceipts"]
        REPO["git repos @ pinned SHA"]
        DOCS["URLs · PDFs · CI config"]
        BTC["OpenTimestamps to Bitcoin"]
    end

    AGENT -->|MCP / CLI call| MCP
    PRIM --> SRC
    MCP ==>|tri-state verdict + evidence| AGENT
```

Two layers. **Primitives** (`bin/`) are the atomic recompute verbs. The **recipe layer**
(`recompute-step`) composes them into one named, ERC-specific step, and the **conformance
vectors** gate every recipe against `public inputs to expected verdict` so no implementation
is trusted — not even this one. The **MCP server** exposes all of it so an agent holds *itself*
to recompute-don't-trust; the heavy work (clone/compile/test, proof fetch, PDF extract) runs
host-side, off the chat, and only the verdict + a short evidence tail crosses the wire.

## The verdict is tri-state

| exit | verdict | meaning | gate |
|:---:|---|---|---|
| `0` | **verified-good** | re-derived and it matches | proceed |
| `1` | **verified-bad** | re-derived and it does **not** match | deny |
| `2` | **UNVERIFIABLE** | couldn't fetch / run / prove | fail-closed if irreversible, else annotate |

Irreversible actions fail-closed on UNVERIFIABLE; reversible ones annotate. An unverifiable
off-chain value can never manufacture a pass.

## Layer 1 — primitives (`bin/`)

| verb | recomputes | against |
|---|---|---|
| `recompute-repo` | a leg/repo — clone @ exact SHA, run its tests **yourself** | the resolved commit |
| `verify-claim` | a citation — which claim-terms actually appear in the source | the URL / PDF text |
| `recheck-ci` | a CI/lint verdict + the rule that produced it | real `gh pr checks` + config |
| `recompute-onchain` | a chain fact — a view fn at a **pinned block** vs a claim | the block (the on-chain SHA) |
| `recompute-commitment` | a digest — `keccak` / `keccak256(abi.encode(…))` | the committed value |
| `recompute-storage-proof` | a storage value — `eth_getProof` MPT inclusion | the block's `stateRoot` |
| `recompute-receipt-proof` | a log/event — the rebuilt receipt trie | the block's `receiptsRoot` |
| `recompute-sp1-proof` | an SP1 Groth16 or Plonk proof (and a FlashProve FPV1 block) — Succinct's official v6.1.0 verifiers, hash-pinned, run locally | the program's vkey |
| `recompute-mutation-survival` | that a suite's tests are **load-bearing** — mutate the source, the suite must catch it | the suite's own KILLED / SURVIVED |
| `lean-kernel-replay` | a built Lean 4 project — every module replayed through Lean's kernel (`leanchecker`), one process each, after a negative control that must be rejected | the kernel, not the build's own `.olean` trust |
| `explain-binary-diff` | two builds of one program: same bytes, and if not, which ELF sections differ, which strings and build paths are only in one, and whether masking given paths explains the difference | the two files themselves |
| `recompute-drift` | our pins against upstream now: a branch or tag's commit, a file's SHA-256, or a value inside a file | the pins file you wrote |

```bash
# clone @ an exact ref and run its tests yourself — the atomic recomputation
bin/recompute-repo https://github.com/owner/repo <sha|branch> "forge test"

# does the source actually say it?
bin/verify-claim https://arxiv.org/abs/2509.24257 "publicly verifiable" "1%"

# a chain fact at a PINNED block vs a claim
bin/recompute-onchain <rpc> 19000000 0xC02aaA39…756Cc2 "decimals()(uint8)" 18

# storage the trustless way — Merkle-inclusion vs stateRoot, not a trusted cast call
bin/recompute-storage-proof <rpc> <block> <address> <slot> [expected]

# an event the trustless way — rebuild the receipt trie vs receiptsRoot, confirm the log
bin/recompute-receipt-proof <rpc> <block> <txhash|index> [<log_address> <topic0>]
bin/recompute-sp1-proof <vkey> <public_values> <proof> [--plonk] [--expect-verdict NAME] [--expect-id 0x..] [--expect-input-digest 0x..] [--selftest]

# prove a suite's tests are load-bearing, not decorative — a guard mutation MUST be killed,
# or the passing suite is green about nothing (the automated form of "prove the check can fail")
bin/recompute-mutation-survival --dir <repo> --test-cmd "npm test" --mutations mutations.json
```

### `lean-kernel-replay`

**What it does not establish.** That a statement means what its name says, or that the theorems are the ones you care
about: it checks that the kernel accepts every declaration, not which declarations exist. Nothing about modules outside the
sources you name, or about a build other than the one on disk. A crashed or over-budget module decides nothing (it is
UNVERIFIABLE, never verified-bad or verified-good). The trust is moved to Lean's kernel and `leanchecker`, not removed.

```bash
cd my-lean-project && lake build
REPLAY_JOBS=4 REPLAY_BUDGET=600 /path/to/recompute-kit/bin/lean-kernel-replay MyLib MyLib.lean
```

It refuses an unbuilt project (`lake build --no-build` must pass), replays a theorem the kernel never checked first and
stops (exit 2) unless it is rejected for that reason, replays each module in its own process with a time budget, and runs
every module that did not replay again alone, so a real rejection is told apart from a crash or a busy machine. Records:
`identity.txt`, `targets.txt`, `results.tsv`, `errors.txt`, `summary.json` (verdict + hashes). On Lean 4.36
`leanchecker` crashes on some parent modules (lean4#17082); `REPLAY_FALLBACK` names a second checker for modules that
crashed or stopped at a checker limit alone, such as leanVM's single-module `KernelReplay.lean` (Apache-2.0, not
included: fetch it at a pinned commit and hash, as the self-test does). It must reject the same negative control, or it
is not used. A module at a limit (`(kernel) deep recursion detected`) is UNVERIFIABLE, never failed; that stop is
usually leanchecker's thread stack, which Lean sizes from `LEAN_STACK_SIZE_KB` (the run prints a hint, and records the
value, `ulimit -s` and the leanchecker and tool sha256 in `identity.txt` and `summary.json`). A crash with exit 137 is
counted as `killed_sigkill`: on Linux often the out-of-memory killer. The self-test
(`tools/lean-kernel-replay/selftest.sh`, CI on x86_64 and arm64) proves each verdict can happen for the right reason.
Adapted from ethereum/EthLib `scripts/replay.sh` (CC0); used for replays of lean-sphincs, EthLib and FlashProve on
x86_64 and aarch64 ([records](https://github.com/trustless-ai/independent-runs)).

### `explain-binary-diff`

**What it does not establish.** Whether a difference matters: two binaries that differ only in debug info or embedded
paths usually behave the same, but the tool does not run them or prove it. It reads ELF section tables (32/64-bit, either
byte order) and does not disassemble or follow relocations: a code section that differs because data moved is reported
as differing, not explained. For non-ELF files it reports byte counts and strings only.

```bash
bin/explain-binary-diff build-a/prog build-b/prog                          # identical? if not, where
bin/explain-binary-diff a/prog b/prog --mask /tmp/build-a --mask /home/ci  # does masking these paths explain it?
```

Exit 0 identical bytes, 1 the files differ (the report says where), 2 UNVERIFIABLE (unreadable, or an ELF that can't be
parsed). The GNU build-id is reported as derived (a hash of the rest), never as a cause. With `--mask`, the verdict says
whether the masked paths explain every differing section, or names the sections that still differ: DWARF debug info, for
example, keeps offsets that depend on where the path strings landed. The self-test
(`tools/explain-binary-diff/selftest.sh`, CI on x86_64 and arm64) builds real programs that differ in known ways
(folder, debug info, a code change, `-ffile-prefix-map`) and checks each verdict, including an independent re-masking.

### `recompute-drift`

**What it does not establish.** Whether a change matters (a new commit may touch nothing you depend on), or that the
pinned value was right in the first place. It compares what is upstream now with what you wrote down; it does not build,
run or verify anything it fetches.

```bash
bin/recompute-drift tools/recompute-drift/pins.example.json --json drift.json
```

Each pin is a `git-ref` (a branch or tag must still point at a commit, via `git ls-remote`: no API, no token), a `url`
with `expect_sha256`, or a `url` with a one-group `regex` and the value it must still give. States: UNCHANGED,
CHANGED (both values reported; a pinned pattern that no longer matches is CHANGED as `pattern_missing`) and UNREACHABLE
(network or HTTP error, unknown ref, git missing), which is **never** counted as unchanged. Exit 0 all unchanged, 1 any
changed, 2 unreachable with nothing changed, 64 a malformed pins file. `tools/test_recompute_drift.py` produces every
state offline against a local server and git repository.

The storage/receipt proofs are the **indexer-uncheatable** layer: a lying or mis-structured RPC
can't fake a value, because the proof has to root to the canonical block header.

Two converters package evidence as a portable receipt, which `recompute-kit-verify` (`verify/`)
checks offline:

| tool | does | does **not** establish |
|---|---|---|
| `attestation-to-receipt` | wraps a gateway WYRIWE attestation (L1–L3 hashes, on-chain record, EIP-712 signature) as an evidence capsule and portable proof object | the attestation itself: re-deriving the hashes, reading the anchor and recovering the signer stay the `/verify` job |
| `export-portable-object` | wraps an existing `receiptos.evidence_capsule.v0` as a portable proof object, byte-identical on re-export; fails closed if the stored `receipt_root` does not recompute | proof validity: a matching root binds identity and integrity only, and `verifier_result` is carried verbatim |

## Layer 2 — recipe layer (`recompute-step`)

Each recipe is one step of the agent-standards flow, recomputed from public inputs by composing
the primitives. `recompute-step list` prints the catalog.

| domain | recipes |
|---|---|
| input provenance (ERC-8299 / WYRIWE) | `wyriwe/raw` · `wyriwe/pipeline` |
| identity & dispatch (ERC-8004 / ERC-8301) | `8004/agent-id` · `8301/task-hash` · `8301/reply-hash` · `8301/reply-digest` · `8301/operation-key` · `ens/namehash` · `name/keccak-binding` |
| agent policy verdicts (ERC-8354, Draft) | `8354/action-commitment` · `8354/verdict-digest` |
| verify & precedence (ERC-8274 / ERC-8263 / EAS) | `8274/verify` · `8263/precedence` · `eas/precedence` |
| eligibility & reputation (ReceiptOS / ERC-8275) | `receiptos/receipt-hash` · `receiptos/ruleset-version` · `receiptos/canonicalize` · `8275/reputation` |
| observation-completeness (scope-contestation) | `scope/binding` · `scope/value-fidelity` · `scope/value-fidelity-onchain` · `scope/contest-verify` · `scope/suite` |
| bounded actions (ERC-8312) | `8312/cap-conservation` · `8312/budget-substrate` |
| Layer-3 defense | `scope/bond-standing` |
| settlement (ERC-8203 SettlementProofRef) | `8203/settlement-proof` |
| composition — attestation envelope (ERC-8294 ↔ ERC-8275/WYRIWE) | `seam4/envelope-align` |
| cross-reference matrix (crc — cross-reference-console) | `crc/claim-id` · `crc/lift-v0` · `crc/cell-verify` |

```bash
bin/recompute-step list
bin/recompute-step scope/contest-verify 5000 1,1,1,3,3,3,2 1 true   # separated = w(a) != w(b)
bin/recompute-step 8263/precedence <digest> <ots_url> [outcome_ts]   # OTS → Bitcoin, strict <
```

`scope/contest-verify` recomputes the four-guard + guard-7 `contest()` separation verdict — the
materiality a Layer-3 completeness bond slashes on — via the real `MajorityClassifier`
plurality/quorum; its guard-5/7 legs compose `scope/value-fidelity[-onchain]`, and a type-2
contest's guard-7 returns UNVERIFIABLE (defers to the source-auth leg) — the tri-state span.

## Conformance

`conformance/agent-flow.vectors.json` is the canonical authority: `public inputs → expected`,
one row per step. **Conformant** = an implementation reproduces every `expected` — *not* that it
matches any one SDK. Expected values are pulled from the **primary artifact** (the deployed
contract / spec), never from a recipe, so a recipe is never tested against itself.

```bash
bin/conformance      # reference recompute (via cast) vs every golden vector
```

### Per-suite conformance (`conformance/<suite>/`)

Beyond the single agent-flow vector file, most ERCs/profiles also ship as their own
**hash-pinned suite** under `conformance/<suite>/` — e.g. `captured-admission-v0`,
`pq-key-binding-v0` and `pq-key-binding-v1`, `dex-calldata-v0`, `tee-inference-v0`. Each
carries a `suite.json` that pins its vectors file **by sha256** and names the adapter command
that grades a candidate against them, plus a `spec.md`/`README.md`:

```bash
bin/conformance-suite --suite conformance/dex-calldata-v0
#   ✓ vectors  sha256 0f88616f3c21ad6f… — matches declared
#   ✓ spec     sha256 6d0f67769b7b83ba… — matches declared
#   3/3 reproduced
#   ✓ CONFORMANT — every vector reproduced
```

`bin/conformance-suite` grades **one** `reporter`-contract check: it feeds the pinned vectors in and
compares the adapter's JSON against them. A `checks[]` (multi-check) manifest needs the check named,
and a `self_grading` adapter it cannot grade at all — that one decides its own verdict, so there is
no result map to compare:

```bash
bin/conformance-suite --suite conformance/erc8275-win-rate-bps-v0 --check conformance
```

Anything it cannot read it **refuses with exit 2 and a sentence**, never a traceback and never
exit 1 — `1` means a vector was refuted, and "I cannot read this declaration" is not a refutation
(#72). The whole-repo runner is the general path, reading each manifest and dispatching on
`adapter.contract`:

```bash
python3 tools/run_conformance.py            # every suite, as its own suite.json declares
```

The pin is the point: the grader recomputes the sha256 of the exact vector bytes and refuses
to run if it drifts from `suite.json`, so a suite can never silently grade against changed
vectors. And a directory under `conformance/` is not evidence that anything runs —
`conformance/uncovered.json` declares, explicitly and never by omission, which suite directories
no runner executes yet (`crc-claim-v0` and `storage-root-v0` among them, which have no
`suite.json` at all). A directory listed there is **not passing, it is not running at all**,
because "no gate" and "green gate" must never read the same.

## MCP server

`mcp/server.py` (FastMCP, streamable-HTTP on `:7079`) exposes 9 tools — `verify_claim`, `recheck_ci`, `recompute_onchain`, `recompute_commitment`,
`recompute_storage_proof`, `recompute_receipt_proof`, `recompute_sp1_proof`, `recompute_step`, and `conformance_run`
(grade a candidate against a hash-pinned suite) — each returning compact
`{verdict, pass, gate, evidence}`. `recompute_repo` is not registered: a test command runs whatever
code the cloned repository ships, so it stays off until per-job isolation (a `--network none` worker)
is enforced. The CLI `bin/recompute-repo` is unchanged. So an agent recomputes-don't-trusts automatically, and the
mesh runs the kit **node-side** (not self-attested) as the always-on audit runtime.

```bash
python mcp/server.py        # native; or use the Dockerfile / docker-compose for a NAS deploy
```

## Install

```bash
git clone <this-repo> && cd recompute-kit
export PATH="$PWD/bin:$PATH"   # or symlink bin/* into your path
```

Dependencies (only what each verb needs):
- `git` + [`gh`](https://cli.github.com) — clone/pin, PR checks, config fetch
- [`foundry`](https://getfoundry.sh) (`cast`, `forge`) — keccak/abi, on-chain reads, `forge test`
- `curl` + [`poppler`](https://poppler.freedesktop.org) (`pdftotext`) — fetch URLs / extract PDFs
- `python3`, plus [`ots`](https://opentimestamps.org) (`pip install opentimestamps-client`) for
  `8263/precedence` and `pycryptodome` (`pip install pycryptodome`) for the in-process keccak in
  `recompute-receipt-proof` (falls back to `cast keccak` if absent)

Contributing: [CONTRIBUTING.md](./CONTRIBUTING.md) says how review and credit work here, and [CONTRIBUTORS.md](./CONTRIBUTORS.md) says who has contributed and how.

CC0 — see [LICENSE](./LICENSE).
