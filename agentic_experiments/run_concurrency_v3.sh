#!/usr/bin/env bash
set -euo pipefail

VLLM_URL="http://localhost:8000"
MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$HOME/agentic_venv/bin/python3"
ORCH="$SCRIPT_DIR/profiling/profiling_orchestrator.py"
TRACES_DIR="$SCRIPT_DIR/traces_v3"

cd "$SCRIPT_DIR"
sudo bash "$SCRIPT_DIR/c6_enable.sh"

mkdir -p "$TRACES_DIR"

for CONCURRENCY in 1 2 4 8 16; do
    echo "[run_concurrency_v3] === A1 (ReAct) Concurrency ${CONCURRENCY} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 20 --max_steps 6 --concurrency $CONCURRENCY --output $TRACES_DIR/A1_concurrent${CONCURRENCY}/workload_traces" \
        --output "$TRACES_DIR/A1_concurrent${CONCURRENCY}" \
        --workload_tag A1 \
        --cstate_config c6on \
        --skip_ftrace \
        --interval_ms 250
    sleep 20
done

echo "[run_concurrency_v3] complete."
