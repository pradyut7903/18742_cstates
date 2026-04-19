#!/usr/bin/env bash
# ============================================================
# Experiment runner helper
# Usage: ./run_experiment.sh <workload_label> <c6_mode> <placement> <cmd> <outdir>
#   c6_mode:   "on" | "off"
#   placement: "default" | "pinned"
#   cmd:       the workload command to run
#   outdir:    where to store profiler output
# ============================================================
set -euo pipefail

WORKLOAD_LABEL="${1:?need workload label}"
C6_MODE="${2:?need c6_mode: on|off}"
PLACEMENT="${3:?need placement: default|pinned}"
CMD="${4:?need cmd}"
OUTDIR="${5:?need outdir}"
DURATION_HINT="${6:-300}"   # hint in seconds, for profiler perf window

PROFILER="/users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py"
NUM_CPUS=40
SOCKET0_CPUS="0-9,20-29"

echo "========================================================"
echo "Experiment: ${WORKLOAD_LABEL} | placement=${PLACEMENT} | C6=${C6_MODE}"
echo "Output:     ${OUTDIR}"
echo "========================================================"

# ---- 1. Toggle C6 ----
if [[ "$C6_MODE" == "on" ]]; then
    echo "[setup] Enabling C6 on all CPUs..."
    for i in $(seq 0 $((NUM_CPUS - 1))); do
        echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null
    done
    echo "[setup] C6 enabled. Verify: $(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable) (expect 0)"
else
    echo "[setup] Disabling C6 on all CPUs..."
    for i in $(seq 0 $((NUM_CPUS - 1))); do
        echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null
    done
    echo "[setup] C6 disabled. Verify: $(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable) (expect 1)"
fi

# ---- 2. Wrap command with pinning ----
if [[ "$PLACEMENT" == "pinned" ]]; then
    WRAPPED_CMD="taskset -c ${SOCKET0_CPUS} ${CMD}"
    echo "[setup] Pinning to socket 0 CPUs: ${SOCKET0_CPUS}"
else
    WRAPPED_CMD="${CMD}"
    echo "[setup] Using default scheduler placement"
fi

# ---- 3. Record pre-conditions ----
mkdir -p "${OUTDIR}"
cat > "${OUTDIR}/pre_conditions.json" <<PRECOND
{
  "workload": "${WORKLOAD_LABEL}",
  "c6_mode": "${C6_MODE}",
  "placement": "${PLACEMENT}",
  "socket0_cpus": "${SOCKET0_CPUS}",
  "c6_disable_cpu0": "$(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable)",
  "cpufreq_governor": "$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo N/A)",
  "cpuidle_governor": "$(cat /sys/devices/system/cpu/cpuidle/current_governor 2>/dev/null || echo N/A)",
  "timestamp_start": "$(date -Iseconds)"
}
PRECOND
echo "[setup] Pre-conditions recorded."

# ---- 4. Run profiler ----
PERF_DUR=$(( DURATION_HINT < 60 ? DURATION_HINT : 60 ))
sudo python3 "${PROFILER}" \
    --cmd "${WRAPPED_CMD}" \
    --output "${OUTDIR}" \
    --rapl_interval_ms 500 \
    --gpu_interval_ms 500 \
    --cstate_interval_ms 500 \
    --perf_duration ${PERF_DUR} \
    --perf_interval 1 \
    --cpuidle_snapshot true \
    --msr_snapshot true \
    --trace_sched_migrate true \
    --gpu_backend nvidia-smi

# ---- 5. Record post-conditions ----
cat >> "${OUTDIR}/pre_conditions.json" <<POSTCOND
{
  "timestamp_end": "$(date -Iseconds)"
}
POSTCOND

echo "[done] Experiment ${WORKLOAD_LABEL} (${PLACEMENT}+C6=${C6_MODE}) complete. Output: ${OUTDIR}"
