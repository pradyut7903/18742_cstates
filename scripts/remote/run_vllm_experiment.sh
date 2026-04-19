#!/bin/bash
# Fixed vLLM C-State experiment for vllm 0.19.0
# C6 off vs C6 on, 3 trials each, 90s inference per run
set -uo pipefail

PROJ="/proj/cpu-utilization-PG0"
VLLM_VENV="$PROJ/vllm_venv_v2"
VLLM_LOAD_GEN="/users/sorendu/18742_Profiler/workload/vllm_load_generator.py"
RESULTS_BASE="$PROJ/exp/vllm_cstate_$(date +%Y%m%d_%H%M%S)"
NUM_CPUS=32
TRIALS=3

export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:/usr/local/cuda-12.4/lib64:${LD_LIBRARY_PATH:-}"
export PATH="/usr/local/cuda-12.4/bin:${PATH}"
export VLLM_ATTENTION_BACKEND="XFORMERS"

mkdir -p "$RESULTS_BASE"
log() { echo "[$(date '+%H:%M:%S')] $*"; }

enable_c6() {
    for i in $(seq 0 $((NUM_CPUS-1))); do
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable >/dev/null 2>&1
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable >/dev/null 2>&1
    done
    log "C6 ENABLED"
}
disable_c6() {
    for i in $(seq 0 $((NUM_CPUS-1))); do
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable >/dev/null 2>&1
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable >/dev/null 2>&1
    done
    log "C6 DISABLED"
}

snapshot_cstate() {
    local out="$1"
    python3 - <<'PYEOF' > "$out" 2>/dev/null
import os, json, time
cpus = sorted([d for d in os.listdir('/sys/devices/system/cpu/') if d.startswith('cpu') and d[3:].isdigit()])
snap = {"timestamp": time.time(), "cpus": {}}
for cpu in cpus:
    base = f"/sys/devices/system/cpu/{cpu}/cpuidle"
    if not os.path.isdir(base): continue
    states = {}
    for s in sorted(os.listdir(base)):
        sp = f"{base}/{s}"
        name = open(f"{sp}/name").read().strip() if os.path.exists(f"{sp}/name") else s
        try:
            usage = int(open(f"{sp}/usage").read().strip())
            time_us = int(open(f"{sp}/time").read().strip())
            disabled = int(open(f"{sp}/disable").read().strip())
        except: continue
        states[name] = {"usage": usage, "time_us": time_us, "disabled": disabled}
    snap["cpus"][cpu] = states
print(json.dumps(snap))
PYEOF
}

start_rapl() {
    local out="$1"
    (while true; do
        ts=$(date +%s%3N)
        for pkg_dir in /sys/class/powercap/intel-rapl:*; do
            [ -d "$pkg_dir" ] || continue
            pkg=$(basename "$pkg_dir" | sed 's/intel-rapl://')
            echo "$pkg" | grep -qP '^\d+$' || continue
            e=$(sudo cat "$pkg_dir/energy_uj" 2>/dev/null || echo 0)
            echo "$ts $pkg $e"
        done
        sleep 0.25
    done) > "$out" 2>/dev/null &
    echo $!
}

start_cpu_freq() {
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

run_vllm() {
    local cstate="$1" trial="$2"
    local tag="VLLM_${cstate}_trial${trial}"
    local out_dir="$RESULTS_BASE/$tag"
    mkdir -p "$out_dir"

    log "--- $tag ---"
    [ "$cstate" = "c6on" ] && enable_c6 || disable_c6
    sleep 2

    # Kill any leftover server
    pkill -f "vllm.entrypoints" 2>/dev/null || true
    pkill -f "api_server"       2>/dev/null || true
    sleep 3

    snapshot_cstate "$out_dir/cstate_pre.json"

    log "Starting vLLM server (0.19.0 syntax)..."
    # vllm 0.19.0: use --no-enable-log-requests (not --disable-log-requests)
    "$VLLM_VENV/bin/python" -m vllm.entrypoints.openai.api_server \
        --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
        --host 0.0.0.0 --port 8000 \
        --dtype float16 \
        --tensor-parallel-size 4 \
        --gpu-memory-utilization 0.85 \
        --max-model-len 1024 \
        --enforce-eager \
        --no-enable-log-requests \
        > "$out_dir/server_log.txt" 2>&1 &
    SERVER_PID=$!
    log "Server PID=$SERVER_PID, waiting for readiness..."

    local ready=0
    for i in $(seq 1 60); do
        sleep 3
        if curl -sf http://localhost:8000/health >/dev/null 2>&1; then
            ready=1; break
        fi
    done

    if [ $ready -eq 0 ]; then
        log "ERROR: Server not ready after 180s — aborting $tag"
        kill $SERVER_PID 2>/dev/null || true
        tail -5 "$out_dir/server_log.txt"
        return 1
    fi
    log "Server ready"

    # Start monitors (after model load, during inference only)
    RAPL_PID=$(start_rapl "$out_dir/rapl_trace.txt")
    FREQ_PID=$(start_cpu_freq "$out_dir/cpu_freq_trace.txt")
    GPU_PID=$(/usr/bin/nvidia-smi \
        --query-gpu=index,timestamp,utilization.gpu,power.draw,clocks.sm,memory.used \
        --format=csv --loop-ms=250 \
        > "$out_dir/gpu_trace.csv" 2>/dev/null & echo $!)

    local t_start=$(date +%s%3N)
    "$VLLM_VENV/bin/python" "$VLLM_LOAD_GEN" \
        --server http://localhost:8000 \
        --rate 3.0 \
        --duration 90 \
        --prompt-len-min 32 \
        --prompt-len-max 256 \
        --max-tokens-min 64 \
        --max-tokens-max 192 \
        --output "$out_dir/vllm_results.jsonl" \
        2>&1 | tee "$out_dir/client_log.txt"
    local t_end=$(date +%s%3N)

    kill $RAPL_PID $FREQ_PID $GPU_PID 2>/dev/null
    wait $RAPL_PID $FREQ_PID $GPU_PID 2>/dev/null || true

    # Clean shutdown
    kill $SERVER_PID 2>/dev/null || true
    sleep 5
    pkill -f "vllm.entrypoints" 2>/dev/null || true

    snapshot_cstate "$out_dir/cstate_post.json"

    local elapsed_s=$(echo "scale=1; ($t_end - $t_start)/1000" | bc)
    echo "{\"elapsed_s\": $elapsed_s, \"workload\": \"vllm\", \"cstate\": \"$cstate\", \"trial\": $trial}" \
        > "$out_dir/run_summary.json"
    log "$tag done | elapsed=${elapsed_s}s | RAPL=$(wc -l < $out_dir/rapl_trace.txt) GPU=$(wc -l < $out_dir/gpu_trace.csv)"
    sleep 5
}

log "=== vLLM C-State Experiment (vllm 0.19.0) ==="
log "Results: $RESULTS_BASE"
sudo echo "sudo OK"
disable_c6

for trial in $(seq 1 $TRIALS); do
    log "=== TRIAL $trial ==="
    for cstate in c6off c6on; do
        run_vllm "$cstate" "$trial"
    done
done

disable_c6
log "=== DONE === Results: $RESULTS_BASE"
ls "$RESULTS_BASE/"
