#!/bin/bash
# Run R00 and R01 (1 trial each) with proper CPU power (RAPL via sudo) and
# CPU frequency (scaling_cur_freq per-core) monitoring.

RL_VENV="/proj/cpu-utilization-PG0/rl_venv"
WORKLOAD="/users/sorendu/18742_Profiler/workload"
RESULTS="/proj/cpu-utilization-PG0/exp/rl_power_freq_$(date +%Y%m%d_%H%M%S)"
NUM_CPUS=32

export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export PATH="/usr/bin:$PATH"

mkdir -p "$RESULTS"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

# -----------------------------------------------------------------------
# C-state helpers
# -----------------------------------------------------------------------
enable_c6() {
    for i in $(seq 0 $((NUM_CPUS-1))); do
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable >/dev/null
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable >/dev/null
    done
    log "C6 ENABLED (C3 disabled=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable), C6 disabled=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state4/disable))"
}

disable_c6() {
    for i in $(seq 0 $((NUM_CPUS-1))); do
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable >/dev/null
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable >/dev/null
    done
    log "C6 DISABLED"
}

# -----------------------------------------------------------------------
# Monitor: RAPL power (requires sudo)
# Format per line: timestamp_ms pkg_name energy_uj
# -----------------------------------------------------------------------
start_rapl_monitor() {
    local out="$1"
    (while true; do
        ts=$(date +%s%3N)
        for pkg_dir in /sys/class/powercap/intel-rapl:*; do
            [ -d "$pkg_dir" ] || continue
            pkg_name=$(basename "$pkg_dir" | sed 's/intel-rapl://')
            # Only package-level (not sub-domains like :0:0)
            echo "$pkg_name" | grep -qP '^\d+$' || continue
            energy=$(sudo cat "$pkg_dir/energy_uj" 2>/dev/null || echo 0)
            echo "$ts $pkg_name $energy"
        done
        sleep 0.25
    done) > "$out" 2>/dev/null &
    echo $!
}

# -----------------------------------------------------------------------
# Monitor: CPU frequency (per-core, all CPUs)
# Format: timestamp_ms cpu0_khz cpu1_khz ... cpu31_khz
# -----------------------------------------------------------------------
start_freq_monitor() {
    local out="$1"
    (while true; do
        ts=$(date +%s%3N)
        freqs=""
        for i in $(seq 0 $((NUM_CPUS-1))); do
            f=$(cat /sys/devices/system/cpu/cpu${i}/cpufreq/scaling_cur_freq 2>/dev/null || echo 0)
            freqs="$freqs $f"
        done
        echo "$ts$freqs"
        sleep 0.25
    done) > "$out" 2>/dev/null &
    echo $!
}

# -----------------------------------------------------------------------
# Run one experiment
# -----------------------------------------------------------------------
run_one() {
    local name="$1" cstate="$2"
    local out_dir="$RESULTS/$name"
    mkdir -p "$out_dir"

    log "===== $name (cstate=$cstate) ====="
    [ "$cstate" = "c6on" ] && enable_c6 || disable_c6
    sleep 2

    # Start monitors
    RAPL_PID=$(start_rapl_monitor "$out_dir/rapl_trace.txt")
    FREQ_PID=$(start_freq_monitor "$out_dir/cpu_freq_trace.txt")
    GPU_PID_BG=""
    /usr/bin/nvidia-smi \
        --query-gpu=index,timestamp,utilization.gpu,power.draw,clocks.sm,memory.used \
        --format=csv --loop-ms=250 \
        > "$out_dir/gpu_trace.csv" 2>/dev/null &
    GPU_PID_BG=$!

    log "Monitors running (RAPL=$RAPL_PID FREQ=$FREQ_PID GPU=$GPU_PID_BG)"

    # Run workload
    "$RL_VENV/bin/python" "$WORKLOAD/rl_train.py" \
        --steps 15 --batch_size 4 --num_generations 4 \
        --max_completion_length 64 \
        --output_dir "$out_dir" \
        2>&1 | tee "$out_dir/training_log.txt"

    # Stop monitors
    kill $RAPL_PID $FREQ_PID $GPU_PID_BG 2>/dev/null
    wait $RAPL_PID $FREQ_PID $GPU_PID_BG 2>/dev/null || true

    log "Done: $name"
    log "RAPL lines: $(wc -l < "$out_dir/rapl_trace.txt")"
    log "Freq lines: $(wc -l < "$out_dir/cpu_freq_trace.txt")"
    log "GPU trace lines: $(wc -l < "$out_dir/gpu_trace.csv")"

    # Quick sanity check on RAPL
    nonzero=$(grep -cv ' 0$' "$out_dir/rapl_trace.txt" 2>/dev/null || echo 0)
    log "RAPL non-zero lines: $nonzero"
}

# Pre-flight
log "Starting CPU power + frequency experiment"
log "Results: $RESULTS"
sudo echo "sudo OK"

run_one "R00_default_c6off" "c6off"
run_one "R01_default_c6on"  "c6on"

disable_c6
log "All done. Results at $RESULTS"
ls "$RESULTS/"
