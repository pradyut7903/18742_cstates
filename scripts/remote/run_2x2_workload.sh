#!/usr/bin/env bash
# ============================================================
# run_2x2_workload.sh - Run a workload in all 4 2x2 conditions
# Usage: ./run_2x2_workload.sh <workload_name> <base_cmd> <done_pattern> <est_duration_s>
# ============================================================
set -euo pipefail

WORKLOAD="${1:?need workload name (e.g. e8_gan)}"
BASE_CMD="${2:?need base command}"
DONE_PATTERN="${3:?need done pattern to detect in log}"
EST_DURATION="${4:-240}"  # estimated workload duration in seconds
RESULTS_BASE="/users/sorendu/experiments/results/${WORKLOAD}"
PROFILER="/users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py"
NUM_CPUS=40
SOCKET0_CPUS="0-9,20-29"

run_condition() {
    local RUN_ID="$1"        # e.g. r00_default_c6off
    local PLACEMENT="$2"     # "default" | "pinned"
    local C6_MODE="$3"       # "off" | "on"
    local CMD="$4"           # actual command to profile

    local OUTDIR="${RESULTS_BASE}/${RUN_ID}"
    mkdir -p "$OUTDIR"

    echo ""
    echo "========================================================"
    echo "Running: ${WORKLOAD} | ${RUN_ID} | placement=${PLACEMENT} C6=${C6_MODE}"
    echo "========================================================"

    # Set C6 state
    if [[ "$C6_MODE" == "on" ]]; then
        for i in $(seq 0 $((NUM_CPUS - 1))); do
            echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null
        done
        echo "[setup] C6 enabled (disable=0)"
    else
        for i in $(seq 0 $((NUM_CPUS - 1))); do
            echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null
        done
        echo "[setup] C6 disabled (disable=1)"
    fi

    # Wrap command with pinning
    local WRAPPED_CMD
    if [[ "$PLACEMENT" == "pinned" ]]; then
        WRAPPED_CMD="taskset -c ${SOCKET0_CPUS} ${CMD}"
        echo "[setup] Pinned to socket0 CPUs: ${SOCKET0_CPUS}"
    else
        WRAPPED_CMD="$CMD"
        echo "[setup] Default placement"
    fi

    # Record pre-conditions
    cat > "${OUTDIR}/pre_conditions.json" <<PRECOND
{
  "workload": "${WORKLOAD}",
  "run_id": "${RUN_ID}",
  "placement": "${PLACEMENT}",
  "c6_mode": "${C6_MODE}",
  "c6_disable_cpu0": "$(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable)",
  "timestamp_start": "$(date -Iseconds)"
}
PRECOND

    # Start profiler in background
    sudo python3 "$PROFILER" \
        --cmd "$WRAPPED_CMD" \
        --output "$OUTDIR" \
        --rapl_interval_ms 500 \
        --gpu_interval_ms 500 \
        --cstate_interval_ms 500 \
        --perf_duration 60 \
        --perf_interval 1 \
        --cpuidle_snapshot true \
        --msr_snapshot true \
        --gpu_backend nvidia-smi \
        2>&1 &
    local PROFILER_PID=$!

    # Monitor for workload completion, then kill ftrace
    local TIMEOUT=$(( EST_DURATION + 60 ))
    local ELAPSED=0
    local FTRACE_KILLED=false

    while sleep 5; do
        ELAPSED=$((ELAPSED + 5))
        if grep -q "$DONE_PATTERN" "${OUTDIR}/training_output.log" 2>/dev/null && [[ "$FTRACE_KILLED" == "false" ]]; then
            echo "[monitor] Workload done! Killing ftrace sampler..."
            FTRACE_PID=$(sudo pgrep -f "ftrace_sampler.*${RUN_ID}" 2>/dev/null | head -1)
            if [ -n "$FTRACE_PID" ]; then
                sudo kill -TERM "$FTRACE_PID" && echo "[monitor] SIGTERM -> ftrace PID=$FTRACE_PID"
            fi
            FTRACE_KILLED=true
        fi
        if [[ "$FTRACE_KILLED" == "true" ]] && [ $ELAPSED -gt $(( EST_DURATION + 30 + 120 )) ]; then
            echo "[monitor] Timeout after ftrace kill, moving on"
            break
        fi
        if [ $ELAPSED -gt $TIMEOUT ]; then
            echo "[monitor] Hard timeout reached"
            FTRACE_PID=$(sudo pgrep -f "ftrace_sampler.*${RUN_ID}" 2>/dev/null | head -1)
            [ -n "$FTRACE_PID" ] && sudo kill -9 "$FTRACE_PID"
            break
        fi
        if ! sudo kill -0 $PROFILER_PID 2>/dev/null; then
            echo "[monitor] Profiler exited"
            break
        fi
    done

    wait $PROFILER_PID 2>/dev/null || true
    echo "[done] ${RUN_ID} complete. Files: $(ls ${OUTDIR} | wc -l)"
}

echo "Starting 2x2 matrix for workload: ${WORKLOAD}"
echo "Base command: ${BASE_CMD}"
echo ""

run_condition "r00_default_c6off" "default" "off" "$BASE_CMD"
run_condition "r01_default_c6on"  "default" "on"  "$BASE_CMD"
run_condition "r10_pinned_c6off"  "pinned"  "off" "$BASE_CMD"
run_condition "r11_pinned_c6on"   "pinned"  "on"  "$BASE_CMD"

echo ""
echo "========================================================"
echo "2x2 matrix COMPLETE for ${WORKLOAD}"
echo "Results in: ${RESULTS_BASE}"
ls "${RESULTS_BASE}"
echo "========================================================"
