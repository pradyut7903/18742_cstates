#!/usr/bin/env bash
# Enable the idle state whose name is exactly C6 on all CPUs.
set -euo pipefail

find_c6_state() {
    local cpu_dir="/sys/devices/system/cpu/cpu0/cpuidle"
    for state_dir in "$cpu_dir"/state*; do
        [ -f "$state_dir/name" ] || continue
        if [ "$(cat "$state_dir/name")" = "C6" ]; then
            basename "$state_dir"
            return 0
        fi
    done
    return 1
}

STATE_NAME="$(find_c6_state)" || {
    echo "[c6_enable] ERROR: could not find a cpuidle state named C6"
    exit 1
}

for i in $(seq 0 $(( $(nproc) - 1 ))); do
    path="/sys/devices/system/cpu/cpu${i}/cpuidle/${STATE_NAME}/disable"
    [ -f "$path" ] && echo 0 > "$path"
done
echo "[c6_enable] C6 enabled on all $(nproc) cores via ${STATE_NAME}"

ENABLED=0
for i in $(seq 0 $(( $(nproc) - 1 ))); do
    path="/sys/devices/system/cpu/cpu${i}/cpuidle/${STATE_NAME}/disable"
    [ -f "$path" ] && val=$(cat "$path") && [ "$val" = "0" ] && ENABLED=$((ENABLED+1))
done
echo "[c6_enable] Verified: $ENABLED cores have C6 enabled"
