#!/usr/bin/env bash
# Self-test for bin/explain-binary-diff: real compiler builds that differ in known ways. CC0-1.0, Echo-Merlini.
# Needs cc (gcc or clang). Each case states what the tool must say.
set -uo pipefail
T=$(cd "$(dirname "$0")/../.." && pwd)/bin/explain-binary-diff; export T; W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
ok=0; bad=0; check() { if [ "$1" = "$2" ]; then echo "SELFTEST OK   $3"; ok=$((ok+1)); else echo "SELFTEST FAIL $3 (got '$1', want '$2')"; bad=$((bad+1)); fi; }
v() { python3 -c 'import json,sys; print(json.load(sys.stdin)["verdict"])'; }
src='#include <stdio.h>
int main(void){ printf("%s %d\n", __FILE__, 42); return 0; }'
build() { mkdir -p "$1"; printf '%s\n' "$src" > "$1/prog.c"; (cd "$1" && cc -O2 ${G:-} ${3:-} -o prog "$1/prog.c"); cp "$1/prog" "$2"; }
starts() { python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r["verdict"].startswith(sys.argv[2]))' "$1" "$2"; }
# 1. Same source, same folder, built twice: identical, exit 0.
build $W/same $W/s1; build $W/same $W/s2
s=0; $T $W/s1 $W/s2 --json > $W/r1 || s=$?; check "$s/$(v < $W/r1)" "0/identical" "same source, same folder: identical bytes"
# 2. Same source in two folders of the same length, no debug info: differs; the paths are named; masking both explains it.
build $W/aaaa $W/p1; build $W/bbbb $W/p2
s=0; $T $W/p1 $W/p2 --json > $W/r2 || s=$?
check "$s" 1 "two folders: the files differ (exit 1)"
check "$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(any("/aaaa" in p for p in r["paths_only_in"]["a"]))' $W/r2)" True "the build path of a is listed among the strings only in a"
s=0; $T $W/p1 $W/p2 --mask $W/aaaa --mask $W/bbbb --json > $W/r3 || s=$?
check "$s/$(starts $W/r3 'differs only in the masked paths')" "1/True" "masking both folders explains the whole difference (build-id reported as derived)"
# 2b. With debug info (-g). Where DWARF puts the path strings depends on the folder names (here random temp folders), so
#     after masking the debug sections are sometimes identical and sometimes keep a few offset bytes apart. Both outcomes
#     are true for their run; what must hold is that the tool's claim is correct: an independent check re-masks each
#     section itself and confirms every section the tool calls identical is identical, and every one it names differs.
G=-g build $W/gggg $W/g1; G=-g build $W/hhhh $W/g2
s=0; $T $W/g1 $W/g2 --mask $W/gggg --mask $W/hhhh --json > $W/r3b || s=$?
echo "  (2b verdict: $(v < $W/r3b))"
claim_ok=$(python3 - $W/g1 $W/g2 $W/r3b "$W/gggg" "$W/hhhh" <<'PY'
import json,sys,importlib.util,importlib.machinery
a,b,rp,ma,mb=sys.argv[1:6]
ld=importlib.machinery.SourceFileLoader("ebd", sys.argv[0] if False else __import__("os").environ["T"]); m=ld.load_module()
A,B=open(a,"rb").read(),open(b,"rb").read(); sa,_=m.parse_elf(A); sb,_=m.parse_elf(B); r=json.load(open(rp))
masks=[ma.encode(),mb.encode()]; ok=True
for s in r["sections_differing"]:
    if s["status"]!="differs" or "note" in s: continue
    n=s["section"]; ca=A[sa[n][0]:sa[n][0]+sa[n][1]]; cb=B[sb[n][0]:sb[n][0]+sb[n][1]]
    same = m.masked(ca,masks)==m.masked(cb,masks)
    if (s["after_mask"]=="identical") != same: ok=False
named=r["verdict"].split(": ",1)[1].split(", ") if r["verdict"].startswith("differs beyond") else []
explained=r["verdict"].startswith("differs only in the masked paths")
ok = ok and (explained or all(x.startswith(".debug") for x in named))
print(ok)
PY
)
check "$s/$claim_ok" "1/True" "with debug info, the verdict matches an independent re-masking of every section"
# 3. A real code change: masking the paths must NOT explain it away.
mkdir -p $W/cccc; printf '%s\n' "${src/42/43}" > $W/cccc/prog.c; (cd $W/cccc && cc -O2 -o prog $W/cccc/prog.c); cp $W/cccc/prog $W/c1
s=0; $T $W/p1 $W/c1 --mask $W/aaaa --mask $W/cccc --json > $W/r4 || s=$?
check "$s/$(starts $W/r4 'differs beyond the masked paths')" "1/True" "a code change is still reported after masking"
check "$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(".text" in r["verdict"] or ".rodata" in r["verdict"])' $W/r4)" True "and the differing code or data section is named"
# 4. The compiler's own fix: -ffile-prefix-map makes the two folders build the same bytes.
build $W/dddd $W/f1 "-ffile-prefix-map=$W/dddd=/src"; build $W/eeee $W/f2 "-ffile-prefix-map=$W/eeee=/src"
s=0; $T $W/f1 $W/f2 --json > $W/r5 || s=$?; check "$s/$(v < $W/r5)" "0/identical" "with -ffile-prefix-map the two folders give identical bytes"
# 5. Can't check is its own verdict: a missing file, and a file that claims to be ELF but is cut short.
s=0; $T $W/p1 $W/missing > /dev/null || s=$?; check "$s" 2 "a missing file is UNVERIFIABLE (exit 2)"
head -c 100 $W/p2 > $W/cut; s=0; $T $W/p1 $W/cut > /dev/null || s=$?; check "$s" 2 "a truncated ELF is UNVERIFIABLE (exit 2), not 'differs'"
# 6. Not ELF: byte counts and strings only.
printf 'hello world one\n' > $W/t1; printf 'hello world two\n' > $W/t2
s=0; $T $W/t1 $W/t2 --json > $W/r6 || s=$?; check "$s/$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r["format"], r["bytes_differing"])' $W/r6)" "1/not ELF 3" "two text files: not ELF, 3 bytes differ"
# 7. Review on #113: only the build ID differs and the mask matches nothing. Exit 1 is right; the mask must get no credit.
printf 'int main(void) { return 0; }\n' > $W/bid.c
if cc -O2 $W/bid.c -Wl,--build-id=0x11111111111111111111111111111111 -o $W/bid1 2>/dev/null \
   && cc -O2 $W/bid.c -Wl,--build-id=0x22222222222222222222222222222222 -o $W/bid2 2>/dev/null; then
  s=0; $T $W/bid1 $W/bid2 --mask /build/not-present --json > $W/r7 || s=$?
  check "$s/$(starts $W/r7 'differs only in the build ID')/$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["mask_hits"]["/build/not-present"])' $W/r7)" \
    "1/True/[0, 0]" "build-ID-only difference with a mask that matches nothing: reported as build ID, mask not credited"
else echo "SELFTEST SKIP  build-ID case: this linker does not take --build-id=0x..."; fi
# 8. Review on #113: neither object has a build ID and only a section's alignment changed. No payload differs, so the
#    build-ID explanation must not appear.
printf 'int value = 42;\n' > $W/al.c
if cc -c $W/al.c -o $W/al1.o 2>/dev/null && objcopy --set-section-alignment .comment=16 $W/al1.o $W/al2.o 2>/dev/null \
   && ! cmp -s $W/al1.o $W/al2.o; then
  s=0; $T $W/al1.o $W/al2.o --mask /build/not-present --json > $W/r8 || s=$?
  check "$s/$(starts $W/r8 'files differ outside the compared section contents')/$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r["build_id"], len(r["sections_differing"]))' $W/r8)" \
    "1/True/{'a': None, 'b': None} 0" "no build ID on either side, alignment-only change: not reported as a build-ID difference"
else echo "SELFTEST SKIP  alignment case: this objcopy does not take --set-section-alignment"; fi
# 9. Review on #113: three equal-sized objects. A/B differ only in the build ID; B/C only in a section alignment; A/C in
#    both. Only A/B may say "only the build ID"; A/C must say the files also differ outside the sections.
printf 'int value = 42;\n' > $W/t9.c
if cc -c $W/t9.c -o $W/t9.o 2>/dev/null && ld -r --build-id=0x11111111111111111111111111111111 $W/t9.o -o $W/t9a.o 2>/dev/null \
   && ld -r --build-id=0x22222222222222222222222222222222 $W/t9.o -o $W/t9b.o 2>/dev/null \
   && objcopy --set-section-alignment .data=8 $W/t9b.o $W/t9c.o 2>/dev/null && ! cmp -s $W/t9b.o $W/t9c.o; then
  for pair in "a b differs only in the build ID" "b c files differ outside the compared section contents" "a c among the compared section contents only the build ID differs"; do
    set -- $pair; x=$1; y=$2; shift 2; want="$*"
    s=0; $T $W/t9$x.o $W/t9$y.o --mask /build/not-present --json > $W/r9$x$y || s=$?
    check "$s/$(starts $W/r9$x$y "$want")" "1/True" "build ID and alignment, pair $x/$y: '$want'"
  done
  # differs_beyond_build_id: false only where the build ID is the whole difference
  for pair in "a b False" "b c True" "a c True"; do
    set -- $pair
    check "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["differs_beyond_build_id"])' $W/r9$1$2)" "$3" "pair $1/$2: differs_beyond_build_id is $3"
  done
else echo "SELFTEST SKIP  build-ID-plus-alignment case: this ld or objcopy lacks --build-id=0x... or --set-section-alignment"; fi
# 10. Review on #113: same build ID, only the first byte of .data changes (42 -> 43). The payload difference must be named,
#     and differs_beyond_build_id must be true: a byte other than the build ID differs, here inside a section.
for val in 42 43; do printf 'int value = %s;\n' "$val" > $W/p10.c; cc -c $W/p10.c -o $W/p10.o 2>/dev/null \
  && ld -r --build-id=0x11111111111111111111111111111111 $W/p10.o -o $W/p10_$val.o 2>/dev/null; done
if [ -s $W/p10_42.o ] && [ -s $W/p10_43.o ] && ! cmp -s $W/p10_42.o $W/p10_43.o; then
  s=0; $T $W/p10_42.o $W/p10_43.o --mask /build/not-present --json > $W/r10 || s=$?
  check "$s/$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r["verdict"], r["differs_beyond_build_id"], r["build_id"]["a"] == r["build_id"]["b"])' $W/r10)" \
    "1/differs beyond the masked paths: .data True True" "same build ID, one byte of .data changed: .data named, differs_beyond_build_id true"
  # The text report must not claim the build ID differs whenever anything differs: here it is set explicitly and equal.
  check "$($T $W/p10_42.o $W/p10_43.o | grep '^build-id:')" "build-id: 11111111111111111111111111111111 vs 11111111111111111111111111111111" \
    "same build ID, one byte of .data changed: the text report shows both IDs without claiming they track the content"
else echo "SELFTEST SKIP  payload-only case: this ld lacks --build-id=0x..."; fi
echo "selftest: $ok ok, $bad failed"; echo "--- example report (case 2, masked)"; $T $W/p1 $W/p2 --mask $W/aaaa --mask $W/bbbb || true
[ $bad -eq 0 ]
