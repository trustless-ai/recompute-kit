#!/usr/bin/env bash
# Self-test for bin/replay-meter (Linux): it records what runs, labels phases, closes its OOM record on TERM, and records
# nothing for a command that does not run. CC0-1.0, Echo-Merlini.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); TOOL=$HERE/../bin/replay-meter; W=$(mktemp -d); trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$W"' EXIT
ok=0; bad=0; check() { if [ "$1" = "$2" ]; then echo "PASS $3"; ok=$((ok+1)); else echo "FAIL $3 (got $1, want $2)"; bad=$((bad+1)); fi; }
[ -x "$TOOL" ] || { echo "FAIL bin/replay-meter missing"; exit 1; }
# Two probes under a command name nothing else uses. prctl(PR_SET_NAME) sets the name the kernel reports (comm); copying
# a binary under a new name does not work where coreutils is one multi-call program (Ubuntu 24.04 runners).
probe='import ctypes, time; ctypes.CDLL(None).prctl(15, b"meterprobe", 0, 0, 0); time.sleep(60)'
python3 -c "$probe" & python3 -c "$probe" &
O=$W/out; bash "$TOOL" "$O" 1 meterprobe nosuchcommand & M=$!
sleep 3; echo work > "$O/phase"; sleep 3
kill -TERM $M; wait $M 2>/dev/null
check "$(grep -cE '^host .* pagesize [0-9]+ ' "$O/machine.txt")" 1 "machine.txt records the page size"
check "$(awk '/^meter sha256/{print $3}' "$O/machine.txt")" "$(sha256sum "$TOOL" | cut -d' ' -f1)" "machine.txt records the meter's own sha256"
check "$(awk '$3=="meterprobe" && $4==2' "$O/procs.tsv" | head -1 | wc -l | tr -d ' ')" 1 "both running probes are counted under their name"
check "$(awk '$3=="meterprobe" && $7>0' "$O/procs.tsv" | head -1 | wc -l | tr -d ' ')" 1 "a peak (VmHWM) is recorded for them"
check "$(awk '$2=="start" && $3=="meterprobe"' "$O/procs.tsv" | head -1 | wc -l | tr -d ' ')/$(awk '$2=="work" && $3=="meterprobe"' "$O/procs.tsv" | head -1 | wc -l | tr -d ' ')" "1/1" "rows carry the phase in force when sampled"
check "$(awk '$3=="nosuchcommand"' "$O/procs.tsv" | wc -l | tr -d ' ')" 0 "a command that does not run gets no row (nothing invented)"
check "$(grep -c ' start oom_kill ' "$O/oom.txt")/$(grep -c ' end oom_kill ' "$O/oom.txt")" "1/1" "TERM closes the OOM record exactly once"
V=$(awk '/^cgroup /{print $2}' "$O/machine.txt")
if [ "$V" = none ]; then echo "SKIP cgroup columns: no readable memory cgroup here"
else check "$(awk 'NR>1 && $4 ~ /^[0-9]+$/' "$O/cgroup-mem.tsv" | wc -l | awk '{print ($1>=3)}')" 1 "cgroup $V readings are numbers, one per interval"; fi
echo "replay-meter selftest: $ok ok, $bad failed"
[ $bad -eq 0 ]
