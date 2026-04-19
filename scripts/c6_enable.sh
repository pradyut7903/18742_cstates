#!/usr/bin/env bash
# Enable C6 on all CPUs (set disable=0 for state3)
for i in $(seq 0 $(( $(nproc) - 1 ))); do
    path="/sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable"
    [ -f "$path" ] && echo 0 > "$path"
done
echo "C6 enabled"
python3 /tmp/check_cstates.py
