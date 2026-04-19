#!/usr/bin/env bash
# Disable C6 on all CPUs (set disable=1 for state3)
for i in $(seq 0 $(( $(nproc) - 1 ))); do
    path="/sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable"
    [ -f "$path" ] && echo 1 > "$path"
done
echo "C6 disabled"
python3 /tmp/check_cstates.py
