#!/bin/bash
# =============================================================================
# RL 2x2 Experiment Runner
# Matrix: (Default | Pinned) x (C6_Off | C6_On), 3 trials each
# Workload: E7 GRPO/RL training on TinyLlama, 4x V100
# =============================================================================

RL_VENV="/proj/cpu-utilization-PG0/rl_venv"
REPO="/users/sorendu/18742_Profiler"
WORKLOAD="$REPO/workload"
RESULTS_BASE="/proj/cpu-utilization-PG0/exp/rl_2x2_$(date +%Y%m%d_%H%M%S)"
NUM_CPUS=32

# RL parameters (from run_commands.md E7 spec, ~3-5 min target)
RL_STEPS=15
RL_BATCH_SIZE=4
RL_NUM_GENERATIONS=4
RL_MAX_COMPLETION_LENGTH=64

# CUDA environment
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export PATH="/usr/bin:$PATH"

mkdir -p "$RESULTS_BASE"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

# -----------------------------------------------------------------------
# C-state control
# -----------------------------------------------------------------------
enable_c6() {
    log "Enabling C3 and C6 on all $NUM_CPUS cores..."
    for i in $(seq 0 $((NUM_CPUS - 1))); do
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable > /dev/null 2>&1
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable > /dev/null 2>&1
    done
    sleep 1
    local c3_dis=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable)
    local c6_dis=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state4/disable)
    log "C-state status: C3 disabled=$c3_dis, C6 disabled=$c6_dis"
}

disable_c6() {
    log "Disabling C3 and C6 on all $NUM_CPUS cores..."
    for i in $(seq 0 $((NUM_CPUS - 1))); do
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable > /dev/null 2>&1
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable > /dev/null 2>&1
    done
    sleep 1
    local c3_dis=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable)
    local c6_dis=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state4/disable)
    log "C-state status: C3 disabled=$c3_dis, C6 disabled=$c6_dis"
}

# -----------------------------------------------------------------------
# C-state snapshot
# -----------------------------------------------------------------------
take_cstate_snapshot() {
    local out_file="$1"
    for cpu in $(seq 0 $((NUM_CPUS - 1))); do
        for s in 0 1 2 3 4; do
            t=$(cat /sys/devices/system/cpu/cpu${cpu}/cpuidle/state${s}/time 2>/dev/null || echo 0)
            u=$(cat /sys/devices/system/cpu/cpu${cpu}/cpuidle/state${s}/usage 2>/dev/null || echo 0)
            n=$(cat /sys/devices/system/cpu/cpu${cpu}/cpuidle/state${s}/name 2>/dev/null || echo "state${s}")
            echo "cpu${cpu} state${s} ${n} time_us=${t} usage=${u}"
        done
    done > "$out_file" 2>/dev/null
}

# -----------------------------------------------------------------------
# Compute C-state delta between pre and post snapshots
# -----------------------------------------------------------------------
compute_cstate_delta() {
    local pre="$1" post="$2" out="$3"
    python3 - "$pre" "$post" "$out" << 'PYEOF'
import sys, json, collections

def parse(fname):
    d = {}
    try:
        with open(fname) as f:
            for line in f:
                parts = line.strip().split()
                if len(parts) < 5: continue
                cpu, state_id, name = parts[0], parts[1], parts[2]
                time_us = int(parts[3].split('=')[1]) if '=' in parts[3] else 0
                usage   = int(parts[4].split('=')[1]) if '=' in parts[4] else 0
                d[(cpu, state_id, name)] = (time_us, usage)
    except: pass
    return d

pre  = parse(sys.argv[1])
post = parse(sys.argv[2])
out  = sys.argv[3]

state_times = collections.defaultdict(list)
for key in post:
    cpu, state_id, name = key
    dt = post[key][0] - pre.get(key, (0,0))[0]
    state_times[name].append(max(0, dt))

avg   = {n: sum(ts)/len(ts) for n, ts in state_times.items()}
total = sum(avg.values())
pct   = {n: round(100.0*t/total, 3) if total > 0 else 0 for n, t in avg.items()}

result = {"state_avg_us": avg, "state_pct": pct, "total_avg_us": total}
with open(out, 'w') as f:
    json.dump(result, f, indent=2)
print("C-state %:", json.dumps(pct, indent=None))
PYEOF
}

# -----------------------------------------------------------------------
# Run a single experiment cell
# -----------------------------------------------------------------------
run_experiment() {
    local config_name="$1"
    local placement="$2"
    local cstate="$3"
    local trial="$4"

    local out_dir="$RESULTS_BASE/${config_name}_trial${trial}"
    mkdir -p "$out_dir"

    log "=========================================="
    log "Config: $config_name | Trial $trial"
    log "Output: $out_dir"
    log "=========================================="

    # Apply C-state
    if [ "$cstate" == "c6on" ]; then enable_c6; else disable_c6; fi
    sleep 2

    # Write metadata
    cat > "$out_dir/metadata.json" << EOF
{
  "config": "$config_name",
  "placement": "$placement",
  "cstate_config": "$cstate",
  "trial": $trial,
  "steps": $RL_STEPS,
  "batch_size": $RL_BATCH_SIZE,
  "num_generations": $RL_NUM_GENERATIONS,
  "max_completion_length": $RL_MAX_COMPLETION_LENGTH,
  "workload": "E7_RL_GRPO",
  "model": "TinyLlama/TinyLlama-1.1B-Chat-v1.0",
  "hostname": "$(hostname)",
  "kernel": "$(uname -r)",
  "cpu_model": "$(grep 'model name' /proc/cpuinfo | head -1 | cut -d: -f2 | xargs)"
}
EOF

    # C-state snapshot (pre)
    log "Taking pre-run C-state snapshot..."
    take_cstate_snapshot "$out_dir/cstate_pre.txt"

    # GPU monitoring
    /usr/bin/nvidia-smi \
        --query-gpu=index,timestamp,utilization.gpu,power.draw,temperature.gpu,clocks.sm,memory.used \
        --format=csv --loop-ms=500 \
        > "$out_dir/gpu_trace.csv" 2>/dev/null &
    GPU_PID=$!

    # RAPL monitoring
    (while true; do
        ts=$(date +%s%3N)
        for pkg in /sys/class/powercap/intel-rapl:*/energy_uj; do
            pkg_id=$(echo "$pkg" | grep -oP 'rapl:\K[^/]+')
            energy=$(cat "$pkg" 2>/dev/null || echo 0)
            echo "$ts $pkg_id $energy"
        done
        sleep 0.5
    done) > "$out_dir/rapl_trace.txt" 2>/dev/null &
    RAPL_PID=$!

    # Run workload
    log "Starting RL training (placement=$placement)..."
    local t0; t0=$(date +%s%3N)

    if [ "$placement" == "pinned" ]; then
        taskset -c 0-15 "$RL_VENV/bin/python" "$WORKLOAD/rl_train.py" \
            --steps "$RL_STEPS" \
            --batch_size "$RL_BATCH_SIZE" \
            --num_generations "$RL_NUM_GENERATIONS" \
            --max_completion_length "$RL_MAX_COMPLETION_LENGTH" \
            --output_dir "$out_dir" \
            2>&1 | tee "$out_dir/training_log.txt"
    else
        "$RL_VENV/bin/python" "$WORKLOAD/rl_train.py" \
            --steps "$RL_STEPS" \
            --batch_size "$RL_BATCH_SIZE" \
            --num_generations "$RL_NUM_GENERATIONS" \
            --max_completion_length "$RL_MAX_COMPLETION_LENGTH" \
            --output_dir "$out_dir" \
            2>&1 | tee "$out_dir/training_log.txt"
    fi

    local t1; t1=$(date +%s%3N)
    local wall_ms=$(( t1 - t0 ))

    # Stop monitors
    kill $GPU_PID $RAPL_PID 2>/dev/null || true
    wait $GPU_PID $RAPL_PID 2>/dev/null || true
    sleep 1

    # C-state snapshot (post)
    log "Taking post-run C-state snapshot..."
    take_cstate_snapshot "$out_dir/cstate_post.txt"

    # Compute deltas
    log "Computing C-state deltas..."
    compute_cstate_delta "$out_dir/cstate_pre.txt" "$out_dir/cstate_post.txt" "$out_dir/cstate_delta.json"

    log "DONE: $config_name trial $trial | wall=${wall_ms}ms"
    echo ""
}

# -----------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------
log "===== RL 2x2 Experiment Matrix ====="
log "Results: $RESULTS_BASE"
log "Workload: $RL_STEPS steps, batch=$RL_BATCH_SIZE, gens=$RL_NUM_GENERATIONS"
echo ""

# Pre-flight checks
log "Pre-flight: checking CUDA..."
"$RL_VENV/bin/python" -c "
import torch
assert torch.cuda.is_available(), 'CUDA not available!'
print(f'CUDA OK: {torch.cuda.device_count()} x {torch.cuda.get_device_name(0)}')
" || { log "ERROR: CUDA check failed"; exit 1; }

log "Pre-flight: checking sudo (for C-state control)..."
sudo echo "sudo OK" || { log "ERROR: Need sudo for C-state control"; exit 1; }

echo ""
log "===== R00: Default + C6 Disabled (baseline) ====="
for trial in 1 2 3; do
    run_experiment "R00_default_c6off" "default" "c6off" "$trial"
done

log "===== R01: Default + C6 Enabled ====="
for trial in 1 2 3; do
    run_experiment "R01_default_c6on" "default" "c6on" "$trial"
done

log "===== R10: Pinned (Socket-0) + C6 Disabled ====="
for trial in 1 2 3; do
    run_experiment "R10_pinned_c6off" "pinned" "c6off" "$trial"
done

log "===== R11: Pinned (Socket-0) + C6 Enabled ====="
for trial in 1 2 3; do
    run_experiment "R11_pinned_c6on" "pinned" "c6on" "$trial"
done

# Restore C-states to original (disabled)
log "Restoring C-states to original state (C6 disabled)..."
disable_c6

log "===== All 12 runs complete! ====="
log "Results: $RESULTS_BASE"
ls -la "$RESULTS_BASE/"
