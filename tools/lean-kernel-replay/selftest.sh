#!/usr/bin/env bash
# Self-test for bin/lean-kernel-replay: proves each verdict can actually happen. CC0-1.0, Echo-Merlini.
# Needs elan/lake on PATH. Builds a throwaway project in a temp folder; touches nothing else.
#   1. a clean project                                   -> verified-good (exit 0)
#   2. the same project plus a theorem the kernel never checked (type False) -> verified-bad (exit 1), bad module named
#   3. a "negative control" that is actually valid        -> UNVERIFIABLE (exit 2): the tool refuses, never verified-good
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); TOOL=$HERE/../../bin/lean-kernel-replay; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
ok=0; bad=0; check() { if [ "$1" = "$2" ]; then echo "SELFTEST OK   $3"; ok=$((ok+1)); else echo "SELFTEST FAIL $3 (got $1, want $2)"; bad=$((bad+1)); fi; }
cd "$W"; lake new demo > /dev/null; cd demo
cat > Demo/Good.lean <<'EOF'
theorem Demo.two : 1 + 1 = 2 := rfl
theorem Demo.and_swap (p q : Prop) (h : p ∧ q) : q ∧ p := ⟨h.2, h.1⟩
EOF
printf 'import Demo.Basic\nimport Demo.Good\n' > Demo.lean
lake build > /dev/null
s=0; REPLAY_OUT=$W/out1 bash "$TOOL" Demo Demo.lean > $W/run1.log 2>&1 || s=$?
check "$s/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out1/summary.json)" '0/"verdict":"verified-good"' "clean project passes"
cat > Demo/Bad.lean <<'EOF'
import Lean
open Lean Elab Command
set_option debug.skipKernelTC true in
run_cmd liftCoreM <| addDecl <| .thmDecl {
  name := `Demo.cheat, levelParams := [], type := mkConst ``False, value := mkConst ``True.intro }
EOF
printf 'import Demo.Basic\nimport Demo.Good\nimport Demo.Bad\n' > Demo.lean
lake build > /dev/null
s=0; REPLAY_OUT=$W/out2 bash "$TOOL" Demo Demo.lean > $W/run2.log 2>&1 || s=$?
check "$s/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out2/summary.json)" '1/"verdict":"verified-bad"' "unchecked theorem makes it fail"
check "$(awk -F'\t' '$1=="Demo.Bad"{print $2}' $W/out2/results.tsv)" failed "the bad module is the one reported failed"
check "$(awk -F'\t' '$1=="Demo.Good"{print $2}' $W/out2/results.tsv)" replayed "the good module still replays"
# Replaying only the parent: leanchecker replays it with the bad child. Today Lean 4.36's leanchecker segfaults there
# (seen on x86_64 and A64FX); a crash must come out UNVERIFIABLE (exit 2), never verified-good. If a later Lean rejects
# instead of crashing, verified-bad (exit 1) is also right. Only exit 0 is wrong.
s=0; REPLAY_OUT=$W/out4 bash "$TOOL" Demo.lean > $W/run4.log 2>&1 || s=$?
check "$([ $s -ne 0 ] && echo not-good || echo GOOD)/$(awk -F'\t' '$1=="Demo"{print $2}' $W/out4/results.tsv)" "not-good/$([ $s -eq 2 ] && echo crashed || echo failed)" "parent of a bad module is never verified-good (exit $s)"
# Fallback for crashed modules. (a) A "checker" that accepts everything must NOT be used: it accepts the control.
s=0; REPLAY_FALLBACK='true {}' REPLAY_OUT=$W/out5 bash "$TOOL" Demo.lean > $W/run5.log 2>&1 || s=$?
check "$(grep -c 'FALLBACK NOT USED' $W/run5.log)/$(grep -o '"fallback_used":"[a-z]*"' $W/out5/summary.json)" '1/"fallback_used":"no"' "a fallback that accepts the control is refused"
# Stack settings and checksums are recorded (WG, 27 Dec 2026: record the wrapper's and leanchecker's sha256 apart, with
# LEAN_STACK_SIZE_KB). out1 ran with it unset; this run sets it.
s=0; LEAN_STACK_SIZE_KB=65536 REPLAY_OUT=$W/out1s bash "$TOOL" Demo/Good.lean > $W/run1s.log 2>&1 || s=$?
check "$s/$(grep -o '"lean_stack_size_kb":"[0-9a-z]*"' $W/out1s/summary.json)/$(grep -o '"lean_stack_size_kb":"[0-9a-z]*"' $W/out1/summary.json)/$(grep -c '^stack: LEAN_STACK_SIZE_KB=65536 ' $W/out1s/identity.txt)" \
  '0/"lean_stack_size_kb":"65536"/"lean_stack_size_kb":"unset"/1' "LEAN_STACK_SIZE_KB is recorded, set and unset"
check "$(grep -o '"leanchecker_sha256":"[0-9a-f]\{64\}"' $W/out1s/summary.json | wc -l | tr -d ' ')/$(grep -o '"tool_sha256":"[0-9a-f]\{64\}"' $W/out1s/summary.json | wc -l | tr -d ' ')" "1/1" "leanchecker and tool sha256 recorded apart"
# A limit stop prints the stack hint, and a SIGKILL crash is counted as killed_sigkill. Both through REPLAY_FALLBACK, which
# runs only for modules that crashed alone: the parent of Demo.Bad does that on Lean 4.36 (see out4).
if [ "$(awk -F'\t' '$1=="Demo"{print $2}' $W/out4/results.tsv)" = crashed ]; then
  # Each stub rejects the control as a kernel does, then simulates its outcome on the real target.
  ctl='[ "$1" = ReplayFixture ] && { echo "Kernel type mismatch in ReplayFixture.unchecked" >&2; exit 1; }'
  printf '#!/bin/sh\n%s\necho "$1"; echo "(kernel) deep recursion detected" >&2; exit 1\n' "$ctl" > $W/fake-limit.sh
  printf '#!/bin/sh\n%s\necho "$1"; kill -9 $$\n' "$ctl" > $W/fake-kill.sh
  # A checker that never loads the fixture: exits 1 and names it, but rejects nothing. Must not be used (review on #112).
  printf '#!/bin/sh\necho "unknown module prefix '"'"'$1'"'"'" >&2; exit 1\n' > $W/fake-noload.sh
  chmod +x $W/fake-limit.sh $W/fake-kill.sh $W/fake-noload.sh
  s=0; REPLAY_FALLBACK="$W/fake-limit.sh {}" REPLAY_OUT=$W/out5l bash "$TOOL" Demo.lean > $W/run5l.log 2>&1 || s=$?
  check "$s/$(awk -F'\t' '$1=="Demo"{print $2}' $W/out5l/results.tsv)/$(grep -c 'HINT: 1 module(s) stopped at a checker limit' $W/run5l.log)" "2/limit/1" "a checker limit is UNVERIFIABLE and prints the stack hint"
  s=0; REPLAY_FALLBACK="$W/fake-kill.sh {}" REPLAY_OUT=$W/out5k bash "$TOOL" Demo.lean > $W/run5k.log 2>&1 || s=$?
  check "$s/$(awk -F'\t' '$1=="Demo"{print $2"/"$4}' $W/out5k/results.tsv)/$(grep -o '"killed_sigkill":[0-9]*' $W/out5k/summary.json)/$(grep -c 'killed with SIGKILL' $W/run5k.log)" '2/crashed/137/"killed_sigkill":1/1' "a SIGKILL crash is counted apart and named, still UNVERIFIABLE"
  check "$(grep -o '"killed_sigkill":[0-9]*' $W/out4/summary.json)" '"killed_sigkill":0' "a segfault is not counted as SIGKILL"
  s=0; REPLAY_FALLBACK="$W/fake-noload.sh {}" REPLAY_OUT=$W/out5n bash "$TOOL" Demo.lean > $W/run5n.log 2>&1 || s=$?
  check "$s/$(grep -c 'FALLBACK NOT USED' $W/run5n.log)/$(grep -o '"fallback_used":"[a-z]*"' $W/out5n/summary.json)/$(wc -l < $W/out5n/pass3.tsv | tr -d ' ')" '2/1/"fallback_used":"no"/0' "a fallback that never loads the control (exit 1, names it) is refused"
else
  echo "SELFTEST SKIP  limit hint and SIGKILL: the parent of Demo.Bad did not crash on this Lean"
fi
# (b) leanVM's single-module KernelReplay.lean (Apache-2.0, fetched at a pinned commit and hash, not vendored).
KR_COMMIT=1dc25498; KR_SHA=718c59abfd093f765ee28bba2d8b7352ce83a00744238f00d03d4fd40dd5debc
if curl -sSfL -o $W/KernelReplay.lean "https://raw.githubusercontent.com/leanEthereum/leanVM/$KR_COMMIT/formal/tools/KernelReplay.lean" 2>/dev/null \
   && echo "$KR_SHA  $W/KernelReplay.lean" | sha256sum -c - > /dev/null 2>&1; then
  (cd $W && LEAN_PATH= lean --root=. -c KernelReplay.c KernelReplay.lean && leanc -O2 -o kernel-replay KernelReplay.c) > $W/kr-build.log 2>&1
  s=0; REPLAY_FALLBACK="$W/kernel-replay replay \"\$LEAN_PATH\" {}" REPLAY_OUT=$W/out6 bash "$TOOL" Demo Demo.lean > $W/run6.log 2>&1 || s=$?
  [ -f $W/out6/results.tsv ] || { echo "--- kr-build.log"; tail -15 $W/kr-build.log; echo "--- run6.log"; tail -15 $W/run6.log; }
  d=$(awk -F'\t' '$1=="Demo"{print $2}' $W/out6/results.tsv 2>/dev/null || true); b=$(awk -F'\t' '$1=="Demo.Bad"{print $2}' $W/out6/results.tsv 2>/dev/null || true)
  check "$s/$b/$(grep -o '"fallback_used":"[a-z]*"' $W/out6/summary.json)" '1/failed/"fallback_used":"yes"' "real fallback is used; the unchecked theorem still fails (parent: $d)"
else
  echo "SELFTEST SKIP  real fallback: could not fetch KernelReplay.lean at $KR_COMMIT with the pinned hash"
fi
# Review on #112, case 1: a reused REPLAY_OUT must never let an earlier run's rows or summary count.
if [ -f $W/out6/summary.json ]; then
  s=0; REPLAY_OUT=$W/out6 bash "$TOOL" Demo.lean > $W/run7.log 2>&1 || s=$?   # same folder, fallback now OFF, parent crashes
  check "$s/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out6/summary.json)" '2/"verdict":"UNVERIFIABLE"' "reused folder: an old fallback row does not turn a crash into good"
fi
# Review on #112, case 2: a requested module that is not built (its child is) must be UNVERIFIABLE, not good.
mkdir -p Demo/Nested; printf 'theorem Demo.Nested.c : 2 = 2 := rfl\n' > Demo/Nested/Child.lean
lake build Demo.Nested.Child > /dev/null 2>&1
printf 'import Demo.Nested.Child\ntheorem Demo.Nested.p : 3 = 3 := rfl\n' > Demo/Nested.lean   # parent: never built
s=0; REPLAY_OUT=$W/out8 bash "$TOOL" Demo/Nested.lean Demo/Nested > $W/run8.log 2>&1 || s=$?
check "$s/$(grep -c 'is not built' $W/run8.log)" "2/1" "an unbuilt requested module is UNVERIFIABLE (lake build --no-build +Module:olean)"
rm -rf Demo/Nested Demo/Nested.lean
# Review on #112, case 3: two module names that differ only by apostrophes must stay two rows.
printf "theorem Demo.q1 : 4 = 4 := rfl\n" > "Demo/Q.lean"; printf "theorem Demo.q2 : 5 = 5 := rfl\n" > "Demo/Q''.lean"
if lake build Demo.Q "Demo.Q''" > $W/q-build.log 2>&1; then
  s=0; REPLAY_OUT=$W/out9 bash "$TOOL" "Demo/Q.lean" "Demo/Q''.lean" > $W/run9.log 2>&1 || s=$?
  check "$s/$(cut -f1 $W/out9/results.tsv 2>/dev/null | tr '\n' ' ')" "0/Demo.Q Demo.Q'' " "names that differ by apostrophes stay two rows, each replayed"
else echo "SELFTEST SKIP  apostrophe names: Lake would not build Demo.Q'' ($(tail -1 $W/q-build.log))"; fi
rm -f "Demo/Q.lean" "Demo/Q''.lean"
printf 'theorem ReplayFixture.unchecked : True := True.intro\n' > $W/GoodFixture.lean
s=0; REPLAY_FIXTURE=$W/GoodFixture.lean REPLAY_OUT=$W/out1 bash "$TOOL" Demo > $W/run3.log 2>&1 || s=$?   # out1 held a GOOD summary
check "$s/$(grep -c 'NEGATIVE CONTROL ACCEPTED' $W/run3.log)/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out1/summary.json)" '2/1/"verdict":"UNVERIFIABLE"' "an accepted negative control stops the run and replaces the old good summary"
# Review on #112, preflight: an early stop in a reused REPLAY_OUT must replace the old summary too, not leave it.
s=0; REPLAY_OUT=$W/out2b bash "$TOOL" Demo/Good.lean > /dev/null 2>&1 || s=$?        # a fresh good run to reuse
s=0; REPLAY_FIXTURE=$W/no-such-fixture.lean REPLAY_OUT=$W/out2b bash "$TOOL" Demo > $W/run10.log 2>&1 || s=$?
check "$s/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out2b/summary.json)" '2/"verdict":"UNVERIFIABLE"' "missing fixture in a reused folder replaces the old good summary"
s=0; (cd $W && REPLAY_OUT=$W/out2b bash "$TOOL" demo) > $W/run11.log 2>&1 || s=$?     # no lakefile in $W
check "$s/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out2b/summary.json)" '2/"verdict":"UNVERIFIABLE"' "no lakefile in a reused folder replaces the old good summary"
echo "selftest: $ok ok, $bad failed"; for f in $W/run*.log; do echo "--- $(basename $f)"; tail -4 $f; done
for d in $W/out1 $W/out2; do echo "=== $d"; for f in targets.txt pass1.tsv pass2.tsv errors.txt; do echo "--- $f"; { cat $d/$f 2>/dev/null || true; } | head -20; done; done
[ $bad -eq 0 ]
