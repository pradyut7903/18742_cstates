#!/bin/bash
# ============================================================
# 3-Workload C-State Experiment Runner
# Workloads: GAN (E8), GNN (E10), vLLM inference (E5)
# Design: C6-off vs C6-on, 3 trials each, no CPU pinning
# ============================================================
set -uo pipefail

# ---- Paths ----
PROJ="/proj/cpu-utilization-PG0"
WORKLOAD_DIR="/users/sorendu/18742_Profiler/workload"
GNN_SCRIPT="/users/sorendu/18742_Profiler/18742_Profiler/gnn_train.py"
GAN_SCRIPT="$WORKLOAD_DIR/gan_train.py"
VLLM_LOAD_GEN="$WORKLOAD_DIR/vllm_load_generator.py"

# Venvs
RL_VENV="$PROJ/rl_venv"       # has torch + torchvision -> used for GAN
GNN_VENV="$PROJ/gnn_venv_v2"  # torch_geometric + ogb
VLLM_VENV="$PROJ/vllm_venv_v2"

RESULTS_BASE="$PROJ/exp/3workloads_$(date +%Y%m%d_%H%M%S)"
NUM_CPUS=32
TRIALS=3

export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:/usr/local/cuda-12.4/lib64:${LD_LIBRARY_PATH:-}"
export PATH="/usr/local/cuda-12.4/bin:${PATH}"

mkdir -p "$RESULTS_BASE"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

# ============================================================
# C-State control
# ============================================================
enable_c6() {
    for i in $(seq 0 $((NUM_CPUS-1))); do
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable >/dev/null 2>&1
        echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable >/dev/null 2>&1
    done
    local s=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state4/disable 2>/dev/null || echo "?")
    log "C6 ENABLED (state4 disabled=$s)"
}

disable_c6() {
    for i in $(seq 0 $((NUM_CPUS-1))); do
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable >/dev/null 2>&1
        echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable >/dev/null 2>&1
    done
    local s=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state4/disable 2>/dev/null || echo "?")
    log "C6 DISABLED (state4 disabled=$s)"
}

# ============================================================
# C-State residency snapshot
# ============================================================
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

# ============================================================
# Monitor starters
# ============================================================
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

start_gpu() {
    local out="$1"
    /usr/bin/nvidia-smi \
        --query-gpu=index,timestamp,utilization.gpu,power.draw,clocks.sm,memory.used \
        --format=csv --loop-ms=250 \
        > "$out" 2>/dev/null &
    echo $!
}

stop_monitors() {
    kill "$@" 2>/dev/null
    wait "$@" 2>/dev/null || true
}

# ============================================================
# GAN experiment (uses RL_VENV which has torch + torchvision)
# ~2 min per run with 300 iters
# ============================================================
run_gan() {
    local cstate="$1" trial="$2"
    local tag="GAN_${cstate}_trial${trial}"
    local out_dir="$RESULTS_BASE/$tag"
    mkdir -p "$out_dir"

    log "--- $tag ---"
    [ "$cstate" = "c6on" ] && enable_c6 || disable_c6
    sleep 2

    snapshot_cstate "$out_dir/cstate_pre.json"
    RAPL_PID=$(start_rapl "$out_dir/rapl_trace.txt")
    FREQ_PID=$(start_cpu_freq "$out_dir/cpu_freq_trace.txt")
    GPU_PID=$(start_gpu "$out_dir/gpu_trace.csv")

    local t_start=$(date +%s%3N)
    "$RL_VENV/bin/python" "$GAN_SCRIPT" \
        --n_iter 300 \
        --batch_size 64 \
        --n_critic 5 \
        --latent_dim 128 \
        --lambda_gp 10 \
        --lr 1e-4 \
        --out_dir "$out_dir/gan_output" \
        2>&1 | tee "$out_dir/train_log.txt"
    local t_end=$(date +%s%3N)

    stop_monitors $RAPL_PID $FREQ_PID $GPU_PID
    snapshot_cstate "$out_dir/cstate_post.json"

    local elapsed_s=$(echo "scale=1; ($t_end - $t_start)/1000" | bc)
    echo "{\"elapsed_s\": $elapsed_s, \"workload\": \"gan\", \"cstate\": \"$cstate\", \"trial\": $trial}" \
        > "$out_dir/run_summary.json"
    log "$tag done in ${elapsed_s}s | RAPL=$(wc -l < $out_dir/rapl_trace.txt) GPU=$(wc -l < $out_dir/gpu_trace.csv)"
}

# ============================================================
# GNN experiment
# ~2 min per run: 2 epochs × 100 steps × ~0.5s/step
# ============================================================
run_gnn() {
    local cstate="$1" trial="$2"
    local tag="GNN_${cstate}_trial${trial}"
    local out_dir="$RESULTS_BASE/$tag"
    mkdir -p "$out_dir"

    log "--- $tag ---"
    [ "$cstate" = "c6on" ] && enable_c6 || disable_c6
    sleep 2

    snapshot_cstate "$out_dir/cstate_pre.json"
    RAPL_PID=$(start_rapl "$out_dir/rapl_trace.txt")
    FREQ_PID=$(start_cpu_freq "$out_dir/cpu_freq_trace.txt")
    GPU_PID=$(start_gpu "$out_dir/gpu_trace.csv")

    local t_start=$(date +%s%3N)
    "$GNN_VENV/bin/python" "$GNN_SCRIPT" \
        --epochs 2 \
        --batch_size 1024 \
        --num_workers 4 \
        --prefetch 2 \
        --hidden_channels 256 \
        --num_layers 3 \
        --num_neighbors "15,10,5" \
        --lr 0.003 \
        --dropout 0.5 \
        --max_steps_per_epoch 100 \
        --log_interval 25 \
        --eval_every 1 \
        --output_dir "$out_dir/gnn_output" \
        2>&1 | tee "$out_dir/train_log.txt"
    local t_end=$(date +%s%3N)

    stop_monitors $RAPL_PID $FREQ_PID $GPU_PID
    snapshot_cstate "$out_dir/cstate_post.json"

    local elapsed_s=$(echo "scale=1; ($t_end - $t_start)/1000" | bc)
    echo "{\"elapsed_s\": $elapsed_s, \"workload\": \"gnn\", \"cstate\": \"$cstate\", \"trial\": $trial}" \
        > "$out_dir/run_summary.json"
    log "$tag done in ${elapsed_s}s"
}

# ============================================================
# vLLM experiment — server + load generator
# ~90s load test per run
# ============================================================
run_vllm() {
    local cstate="$1" trial="$2"
    local tag="VLLM_${cstate}_trial${trial}"
    local out_dir="$RESULTS_BASE/$tag"
    mkdir -p "$out_dir"

    log "--- $tag ---"
    [ "$cstate" = "c6on" ] && enable_c6 || disable_c6
    sleep 2

    # Kill any leftover vllm server
    pkill -f "vllm.entrypoints" 2>/dev/null || true
    sleep 2

    snapshot_cstate "$out_dir/cstate_pre.json"

    # Start vllm server
    log "Starting vLLM server..."
    export VLLM_ATTENTION_BACKEND="XFORMERS"
    "$VLLM_VENV/bin/python" -m vllm.entrypoints.openai.api_server \
        --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
        --host 0.0.0.0 --port 8000 \
        --dtype float16 \
        --tensor-parallel-size 4 \
        --gpu-memory-utilization 0.85 \
        --max-model-len 1024 \
        --enforce-eager \
        --disable-log-requests \
        > "$out_dir/server_log.txt" 2>&1 &
    SERVER_PID=$!
    log "vLLM server PID=$SERVER_PID — waiting for readiness..."

    # Wait for server to be ready (up to 120s)
    local ready=0
    for i in $(seq 1 48); do
        sleep 2.5
        if curl -sf http://localhost:8000/health >/dev/null 2>&1; then
            ready=1; break
        fi
    done
    if [ $ready -eq 0 ]; then
        log "ERROR: vLLM server did not start within 120s — skipping $tag"
        kill $SERVER_PID 2>/dev/null || true
        return 1
    fi
    log "vLLM server ready"

    # Start monitors AFTER server loads model (so we measure inference, not load)
    RAPL_PID=$(start_rapl "$out_dir/rapl_trace.txt")
    FREQ_PID=$(start_cpu_freq "$out_dir/cpu_freq_trace.txt")
    GPU_PID=$(start_gpu "$out_dir/gpu_trace.csv")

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

    stop_monitors $RAPL_PID $FREQ_PID $GPU_PID

    # Kill server cleanly
    kill $SERVER_PID 2>/dev/null || true
    sleep 3
    pkill -f "vllm.entrypoints" 2>/dev/null || true

    snapshot_cstate "$out_dir/cstate_post.json"

    local elapsed_s=$(echo "scale=1; ($t_end - $t_start)/1000" | bc)
    echo "{\"elapsed_s\": $elapsed_s, \"workload\": \"vllm\", \"cstate\": \"$cstate\", \"trial\": $trial}" \
        > "$out_dir/run_summary.json"
    log "$tag done in ${elapsed_s}s"

    # Cool-down after vllm (GPU memory release)
    sleep 5
}

# ============================================================
# Preflight
# ============================================================
log "============================================================"
log "3-Workload C-State Experiment"
log "Results base: $RESULTS_BASE"
log "============================================================"
sudo echo "sudo OK" || { log "ERROR: sudo not available"; exit 1; }

# Check venvs exist
[ -d "$RL_VENV" ]   || { log "ERROR: rl_venv missing";   exit 1; }
[ -d "$GNN_VENV" ]  || { log "ERROR: gnn_venv_v2 missing — run setup_gnn_vllm_venvs.sh first"; exit 1; }
[ -d "$VLLM_VENV" ] || { log "WARNING: vllm_venv_v2 missing — skipping vllm workload"; SKIP_VLLM=1; }
SKIP_VLLM=${SKIP_VLLM:-0}

disable_c6  # start clean

# ============================================================
# Main experiment loop
# ============================================================
for trial in $(seq 1 $TRIALS); do
    log "====== TRIAL $trial / $TRIALS ======"
    for cstate in c6off c6on; do
        run_gan  "$cstate" "$trial"
        run_gnn  "$cstate" "$trial"
        if [ "$SKIP_VLLM" = "0" ]; then
            run_vllm "$cstate" "$trial"
        fi
    done
done

disable_c6
log "============================================================"
log "ALL EXPERIMENTS COMPLETE"
log "Results: $RESULTS_BASE"
ls -la "$RESULTS_BASE/"
