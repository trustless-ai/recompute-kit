#!/usr/bin/env bash
# Self-test for bin/lean-kernel-crosscheck: each verdict must be able to happen, per kernel, for the right reason.
# CC0-1.0, Echo-Merlini. Needs elan/lake on PATH and XK_RELEASE (the unpacked Lean 4.35.0 release). Builds a throwaway
# project in a temp folder; touches nothing else.
#   1. a clean project                                    -> each kernel verified-good (exit 0)
#   2. the same project plus a theorem never kernel-checked -> each kernel verified-bad (exit 1)
#   3. a "kernel" that accepts everything                  -> refused by its controls: not_used, UNVERIFIABLE (exit 2)
#   4. a "kernel" that rejects everything                  -> refused by the correct control: not_used (exit 2)
#   5. a stop before any verdict in a reused output folder  -> the old summary is replaced by UNVERIFIABLE
#   6. a macOS ._ sidecar next to the sources               -> left out, listed in skipped.txt, each kernel verified-good
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); TOOL=$HERE/../../bin/lean-kernel-crosscheck; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
: "${XK_RELEASE:?set XK_RELEASE to the unpacked Lean 4.35.0 release}"
ok=0; bad=0; check() { if [ "$1" = "$2" ]; then echo "SELFTEST OK   $3"; ok=$((ok+1)); else echo "SELFTEST FAIL $3 (got $1, want $2)"; bad=$((bad+1)); fi; }
v() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["kernels"][sys.argv[2]]["verdict"])' "$1" "$2" 2>/dev/null || echo none; }
cd "$W"; lake new demo > /dev/null; cd demo
cat > Demo/Good.lean <<'EOF'
theorem Demo.two : 1 + 1 = 2 := rfl
theorem Demo.and_swap (p q : Prop) (h : p ∧ q) : q ∧ p := ⟨h.2, h.1⟩
def Demo.double (n : Nat) : Nat := n + n
theorem Demo.double_two : Demo.double 2 = 4 := rfl
EOF
printf 'import Demo.Basic\nimport Demo.Good\n' > Demo.lean
lake build > /dev/null

# 1. clean
s=0; XK_OUT=$W/out1 bash "$TOOL" Demo Demo.lean > $W/run1.log 2>&1 || s=$?
check "$s/$(v $W/out1/summary.json nanoda)/$(v $W/out1/summary.json con-leche)" "0/verified-good/verified-good" "clean project: each kernel verified-good"
[ $s -eq 0 ] || tail -20 $W/run1.log

# 2. a theorem of type False that the kernel never checked
cat > Demo/Bad.lean <<'EOF'
import Lean
open Lean Elab Command
set_option debug.skipKernelTC true in
run_cmd liftCoreM <| addDecl <| .thmDecl {
  name := `Demo.cheat, levelParams := [], type := mkConst ``False, value := mkConst ``True.intro }
EOF
printf 'import Demo.Basic\nimport Demo.Good\nimport Demo.Bad\n' > Demo.lean
lake build > /dev/null
s=0; XK_OUT=$W/out2 bash "$TOOL" Demo Demo.lean > $W/run2.log 2>&1 || s=$?
check "$s/$(v $W/out2/summary.json nanoda)/$(v $W/out2/summary.json con-leche)" "1/verified-bad/verified-bad" "unchecked theorem: each kernel verified-bad"
grep -q cheat $W/out2/errors.txt && check yes yes "the rejected declaration is named in errors.txt" || check no yes "the rejected declaration is named in errors.txt"

# 3 and 4. fake releases: the real exporter source, a fake kernel
for fake in accept reject; do
  F=$W/fake-$fake; mkdir -p $F/bin $F/src/lean/LeanExport; cp "$XK_RELEASE/src/lean/LeanExport/Basic.lean" $F/src/lean/LeanExport/
  printf '#!/bin/sh\nexit %s\n' "$([ $fake = accept ] && echo 0 || echo 1)" > $F/bin/nanoda_bin; chmod +x $F/bin/nanoda_bin
  s=0; XK_RELEASE=$F XK_KERNELS=nanoda XK_OUT=$W/out-$fake bash "$TOOL" Demo/Good.lean > $W/run-$fake.log 2>&1 || s=$?
  o=$(awk -F'\t' '$1=="nanoda"{print $2}' $W/out-$fake/results.tsv 2>/dev/null)
  check "$s/$o/$(v $W/out-$fake/summary.json nanoda)" "2/not_used/UNVERIFIABLE" "a kernel that would $fake everything is refused by its controls"
done

# 5. reused folder, early stop: the old verified-good summary must not survive
s=0; XK_RELEASE=$W/nowhere XK_OUT=$W/out1 bash "$TOOL" Demo > $W/run5.log 2>&1 || s=$?
check "$s/$(grep -o '"verdict":"[A-Za-z-]*"' $W/out1/summary.json)" '2/"verdict":"UNVERIFIABLE"' "a stop in a reused folder replaces the old summary"

# 6. a macOS AppleDouble sidecar in a source folder is no module
rm -f Demo/Bad.lean; printf 'import Demo.Basic\nimport Demo.Good\n' > Demo.lean; lake build > /dev/null
printf '\0\5\26\7\0\2\0\0Mac OS X' > Demo/._Good.lean
s=0; XK_OUT=$W/out6 bash "$TOOL" Demo Demo.lean > $W/run6.log 2>&1 || s=$?
check "$s/$(v $W/out6/summary.json nanoda)/$(v $W/out6/summary.json con-leche)/$(cat $W/out6/skipped.txt 2>/dev/null)" \
  "0/verified-good/verified-good/Demo/._Good.lean" "a ._ sidecar is left out and listed in skipped.txt"
[ $s -eq 0 ] || tail -5 $W/run6.log

echo "selftest: $ok ok, $bad failed"
[ $bad -eq 0 ]
