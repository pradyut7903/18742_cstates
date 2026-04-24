#!/usr/bin/env bash
set -euo pipefail

VLLM_URL="http://localhost:8000"
MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$HOME/agentic_venv/bin/python3"
ORCH="$SCRIPT_DIR/profiling/profiling_orchestrator.py"

while [[ $# -gt 0 ]]; do
    case $1 in
        --vllm_url) VLLM_URL="$2"; shift 2;;
        --model) MODEL="$2"; shift 2;;
        *) echo "Unknown arg: $1"; exit 1;;
    esac
done

cd "$SCRIPT_DIR"
sudo bash "$SCRIPT_DIR/c6_enable.sh"

for BATCH in 1 2 4 8 16; do
    echo "[run_scaling] === A1 batch ${BATCH} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks $((BATCH * 5)) --max_steps 6 --output $SCRIPT_DIR/traces/A1_batch${BATCH}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A1_batch${BATCH}" \
        --workload_tag A1 \
        --cstate_config c6on \
        --interval_ms 250
    sleep 20

    echo "[run_scaling] === A2 batch ${BATCH} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/rag_pipeline.py --vllm_url $VLLM_URL --model '$MODEL' --num_queries $((BATCH * 5)) --corpus_size 100000 --output $SCRIPT_DIR/traces/A2_batch${BATCH}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A2_batch${BATCH}" \
        --workload_tag A2 \
        --cstate_config c6on \
        --interval_ms 250
    sleep 20
done

echo "[run_scaling] complete"
