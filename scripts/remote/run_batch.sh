#!/usr/bin/env bash
# Batch runner for remaining 2x2 experiments
set -euo pipefail

PROFILER="/users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py"
RESULTS_BASE="/users/sorendu/experiments/results"
NUM_CPUS=40
SOCKET0_CPUS="0-9,20-29"

export PATH="/usr/local/cuda-12.4/bin:$PATH"
export LD_LIBRARY_PATH="/usr/local/cuda-12.4/lib64:$LD_LIBRARY_PATH"

# ---- Helper: set C6 state ----
set_c6() {
    local mode="$1"  # on | off
    for i in $(seq 0 $((NUM_CPUS - 1))); do
        if [[ "$mode" == "on" ]]; then
            echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null
        else
            echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null
        fi
    done
    echo "[c6] C6 ${mode} (cpu0 disable=$(cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable))"
}

# ---- Helper: run one profiled experiment ----
run_one() {
    local OUTDIR="$1"
    local CMD="$2"
    local DONE_PATTERN="$3"
    local TIMEOUT="${4:-300}"

    mkdir -p "$OUTDIR"
    echo "[run] outdir=$OUTDIR"

    sudo python3 "$PROFILER" \
        --cmd "$CMD" \
        --output "$OUTDIR" \
        --rapl_interval_ms 500 \
        --gpu_interval_ms 500 \
        --cstate_interval_ms 500 \
        --perf_duration 60 \
        --perf_interval 1 \
        --cpuidle_snapshot true \
        --msr_snapshot true \
        --gpu_backend nvidia-smi \
        > "${OUTDIR}/orchestrator.log" 2>&1 &
    local PROFILER_PID=$!

    local ELAPSED=0
    local FTRACE_KILLED=false
    while sleep 5; do
        ELAPSED=$((ELAPSED + 5))
        if grep -q "$DONE_PATTERN" "${OUTDIR}/training_output.log" 2>/dev/null && [[ "$FTRACE_KILLED" == "false" ]]; then
            echo "[monitor] Done pattern found! Killing ftrace..."
            FTRACE_PID=$(sudo pgrep -f "ftrace_sampler" 2>/dev/null | head -1)
            if [ -n "$FTRACE_PID" ]; then
                sudo kill -TERM "$FTRACE_PID" 2>/dev/null && echo "[monitor] SIGTERM -> ftrace $FTRACE_PID"
            fi
            FTRACE_KILLED=true
        fi
        if ! sudo kill -0 $PROFILER_PID 2>/dev/null; then
            echo "[monitor] Profiler exited"
            break
        fi
        if [ $ELAPSED -gt $TIMEOUT ]; then
            echo "[monitor] Timeout ($TIMEOUT s), force-continuing"
            FTRACE_PID=$(sudo pgrep -f "ftrace_sampler" 2>/dev/null | head -1)
            [ -n "$FTRACE_PID" ] && sudo kill -9 "$FTRACE_PID" 2>/dev/null || true
            break
        fi
    done
    wait $PROFILER_PID 2>/dev/null || true
    echo "[done] Files: $(ls ${OUTDIR} | wc -l)"
}

# ========================================================================
# E8: GAN Training (WGAN-GP on CIFAR-10) - 600 generator iterations
# ========================================================================
GAN_PY="/users/sorendu/pradyut/gan_venv/bin/python"
GAN_SCRIPT="/users/sorendu/pradyut/workload/gan_train.py"
GAN_DONE="Training complete"

run_gan() {
    local RUN_ID="$1"; local PLACEMENT="$2"; local C6="$3"
    local OUTDIR="${RESULTS_BASE}/e8_gan/${RUN_ID}"
    local GAN_OUT="${OUTDIR}/gan_output"
    mkdir -p "$GAN_OUT"
    local CMD="bash -c 'export PATH=/usr/local/cuda-12.4/bin:\$PATH && export LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:\$LD_LIBRARY_PATH && ${GAN_PY} ${GAN_SCRIPT} --n_iter 600 --batch_size 64 --n_critic 5 --latent_dim 128 --lambda_gp 10 --lr 1e-4 --out_dir ${GAN_OUT}'"
    if [[ "$PLACEMENT" == "pinned" ]]; then
        CMD="bash -c 'export PATH=/usr/local/cuda-12.4/bin:\$PATH && export LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:\$LD_LIBRARY_PATH && taskset -c ${SOCKET0_CPUS} ${GAN_PY} ${GAN_SCRIPT} --n_iter 600 --batch_size 64 --n_critic 5 --latent_dim 128 --lambda_gp 10 --lr 1e-4 --out_dir ${GAN_OUT}'"
    fi
    echo ""; echo "=== E8 GAN | ${RUN_ID} | ${PLACEMENT} + C6=${C6} ==="; set_c6 "$C6"
    run_one "$OUTDIR" "$CMD" "$GAN_DONE" 300
}

# ========================================================================
# E7: RL Training (GRPO on TinyLlama)
# ========================================================================
RL_PY="/users/sorendu/pradyut/rl_venv/bin/python"
RL_SCRIPT="/users/sorendu/pradyut/workload/rl_train.py"
RL_DONE="Training complete"

run_rl() {
    local RUN_ID="$1"; local PLACEMENT="$2"; local C6="$3"
    local OUTDIR="${RESULTS_BASE}/e7_rl/${RUN_ID}"
    local RL_OUT="${OUTDIR}/rl_output"
    mkdir -p "$RL_OUT"
    local BASE="${RL_PY} ${RL_SCRIPT} --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir ${RL_OUT}"
    local CMD="$BASE"
    if [[ "$PLACEMENT" == "pinned" ]]; then
        CMD="taskset -c ${SOCKET0_CPUS} $BASE"
    fi
    echo ""; echo "=== E7 RL | ${RUN_ID} | ${PLACEMENT} + C6=${C6} ==="; set_c6 "$C6"
    run_one "$OUTDIR" "$CMD" "$RL_DONE" 600
}

# ========================================================================
# E10: GNN Training (GraphSAGE on ogbn-products)
# ========================================================================
GNN_PY="/proj/cpu-utilization-PG0/gnn_venv/bin/python"
GNN_SCRIPT="/users/sorendu/pradyut/18742_Profiler/gnn_train.py"
GNN_DONE="Done."
GNN_DATASET="/proj/cpu-utilization-PG0/datasets/ogbn_products"

run_gnn() {
    local RUN_ID="$1"; local PLACEMENT="$2"; local C6="$3"
    local OUTDIR="${RESULTS_BASE}/e10_gnn/${RUN_ID}"
    local GNN_OUT="${OUTDIR}/gnn_output"
    mkdir -p "$GNN_OUT"
    local BASE="${GNN_PY} ${GNN_SCRIPT} --epochs 3 --batch_size 1024 --num_workers 4 --prefetch 2 --hidden_channels 256 --num_layers 3 --num_neighbors 15,10,5 --lr 0.003 --dropout 0.5 --log_interval 50 --eval_every 1 --output_dir ${GNN_OUT}"
    local CMD="$BASE"
    if [[ "$PLACEMENT" == "pinned" ]]; then
        CMD="taskset -c ${SOCKET0_CPUS} $BASE"
    fi
    echo ""; echo "=== E10 GNN | ${RUN_ID} | ${PLACEMENT} + C6=${C6} ==="; set_c6 "$C6"
    run_one "$OUTDIR" "$CMD" "$GNN_DONE" 600
}

# ========================================================================
# MAIN: Run all experiments
# ========================================================================

# E8 GAN remaining conditions (R00 already done)
echo ""; echo "======== E8 GAN Experiments ========"
run_gan "r01_default_c6on"  "default" "on"
run_gan "r10_pinned_c6off"  "pinned"  "off"
run_gan "r11_pinned_c6on"   "pinned"  "on"

# E7 RL all conditions
echo ""; echo "======== E7 RL Experiments ========"
run_rl "r00_default_c6off" "default" "off"
run_rl "r01_default_c6on"  "default" "on"
run_rl "r10_pinned_c6off"  "pinned"  "off"
run_rl "r11_pinned_c6on"   "pinned"  "on"

# E10 GNN all conditions
echo ""; echo "======== E10 GNN Experiments ========"
run_gnn "r00_default_c6off" "default" "off"
run_gnn "r01_default_c6on"  "default" "on"
run_gnn "r10_pinned_c6off"  "pinned"  "off"
run_gnn "r11_pinned_c6on"   "pinned"  "on"

echo ""
echo "========================================================"
echo "ALL EXPERIMENTS COMPLETE"
echo "Results:"
ls -la "${RESULTS_BASE}"/e{7,8,10}_*/
echo "========================================================"
