#!/usr/bin/env bash
# =============================================================================
# smoke_test.sh — Quick smoke test to validate the full pipeline
#
# Runs each workload for 1 task/query with minimal profiling.
# No C-state control — just checks that everything is connected.
#
# Usage:
#   bash smoke_test.sh [--vllm_url URL] [--model MODEL]
# =============================================================================
set -euo pipefail

VLLM_URL="http://localhost:8000"
MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$HOME/agentic_venv"
PYTHON="$VENV/bin/python3"
TRACES="$SCRIPT_DIR/traces/smoke_test"

while [[ $# -gt 0 ]]; do
    case $1 in
        --vllm_url) VLLM_URL="$2"; shift 2;;
        --model)    MODEL="$2";    shift 2;;
        *) echo "Unknown arg: $1"; exit 1;;
    esac
done

mkdir -p "$TRACES"

log() { echo "[smoke_test $(date '+%H:%M:%S')] $*"; }

# Check vLLM
log "Checking vLLM at $VLLM_URL..."
if ! curl -sf "$VLLM_URL/health" > /dev/null 2>&1; then
    log "ERROR: vLLM not running. Start with: bash start_vllm.sh"
    exit 1
fi
log "vLLM: OK"

run_workload() {
    local name="$1"
    local cmd="$2"
    local out="$TRACES/${name}"
    mkdir -p "$out"
    log "Running $name..."
    if eval "$cmd" > "$out/output.log" 2>&1; then
        log "  $name: PASSED"
    else
        log "  $name: FAILED (check $out/output.log)"
        cat "$out/output.log" | tail -20
    fi
}

# A1: ReAct (1 task, 2 steps max)
run_workload "A1_ReAct" \
    "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py \
     --vllm_url $VLLM_URL --model '$MODEL' \
     --num_tasks 1 --max_steps 2 --output '$TRACES/A1'"

# A2: RAG (5 queries, small corpus)
run_workload "A2_RAG" \
    "$PYTHON $SCRIPT_DIR/workloads/rag_pipeline.py \
     --vllm_url $VLLM_URL --model '$MODEL' \
     --num_queries 5 --corpus_size 1000 --output '$TRACES/A2'"

# A3: LangChain (2 queries)
run_workload "A3_LangChain" \
    "$PYTHON $SCRIPT_DIR/workloads/langchain_qa.py \
     --vllm_url $VLLM_URL --model '$MODEL' \
     --num_queries 2 --output '$TRACES/A3'"

# A4: SWE-Agent (1 coding task)
run_workload "A4_SWEAgent" \
    "$PYTHON $SCRIPT_DIR/workloads/swe_agent_runner.py \
     --vllm_url $VLLM_URL --model '$MODEL' \
     --num_tasks 1 --max_steps 3 --output '$TRACES/A4'"

# A5: Reflexion (2 tasks, 2 trials)
run_workload "A5_Reflexion" \
    "$PYTHON $SCRIPT_DIR/workloads/reflexion_math.py \
     --vllm_url $VLLM_URL --model '$MODEL' \
     --num_tasks 2 --max_trials 2 --output '$TRACES/A5'"

# Test samplers (run for 5 seconds each)
log "Testing profiling samplers (5s each)..."
"$PYTHON" "$SCRIPT_DIR/profiling/gpu_sampler.py" \
    --output "$TRACES/test_gpu.csv" --interval_ms 500 &
GPU_PID=$!
"$PYTHON" "$SCRIPT_DIR/profiling/rapl_sampler.py" \
    --output "$TRACES/test_rapl.csv" --interval_ms 500 &
RAPL_PID=$!
"$PYTHON" "$SCRIPT_DIR/profiling/cstate_monitor.py" \
    --output "$TRACES/test_cstate.csv" --interval_ms 500 &
CS_PID=$!
"$PYTHON" "$SCRIPT_DIR/profiling/cpu_sampler.py" \
    --output "$TRACES/test_cpu.csv" --interval_ms 500 &
CPU_PID=$!
"$PYTHON" "$SCRIPT_DIR/profiling/memory_sampler.py" \
    --output "$TRACES/test_mem.csv" --interval_ms 1000 &
MEM_PID=$!

sleep 5
kill $GPU_PID $RAPL_PID $CS_PID $CPU_PID $MEM_PID 2>/dev/null || true
wait 2>/dev/null || true

log "Sampler output:"
for f in test_gpu.csv test_rapl.csv test_cstate.csv test_cpu.csv test_mem.csv; do
    if [ -f "$TRACES/$f" ]; then
        LINES=$(wc -l < "$TRACES/$f")
        log "  $f: $LINES lines — OK"
    else
        log "  $f: MISSING — check for errors"
    fi
done

log ""
log "=== SMOKE TEST COMPLETE ==="
log "Results in: $TRACES"
log ""
log "If all workloads and samplers passed, run the full experiments:"
log "  sudo bash run_experiments.sh --vllm_url $VLLM_URL --model '$MODEL'"
