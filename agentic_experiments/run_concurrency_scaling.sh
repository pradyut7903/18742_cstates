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

for CONCURRENCY in 1 2 4 8 16; do
    echo "[run_concurrency] === A1 (ReAct) Concurrency ${CONCURRENCY} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 20 --max_steps 6 --concurrency $CONCURRENCY --output $SCRIPT_DIR/traces/A1_concurrent${CONCURRENCY}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A1_concurrent${CONCURRENCY}" \
        --workload_tag A1 \
        --cstate_config c6on \
        --skip_ftrace \
        --interval_ms 250
    sleep 20

    echo "[run_concurrency] === A2 (RAG) Concurrency ${CONCURRENCY} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/rag_pipeline.py --vllm_url $VLLM_URL --model '$MODEL' --num_queries 20 --corpus_size 50000 --concurrency $CONCURRENCY --output $SCRIPT_DIR/traces/A2_concurrent${CONCURRENCY}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A2_concurrent${CONCURRENCY}" \
        --workload_tag A2 \
        --cstate_config c6on \
        --skip_ftrace \
        --interval_ms 250
    sleep 20

    echo "[run_concurrency] === A3 (LangChain QA) Concurrency ${CONCURRENCY} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/langchain_qa.py --vllm_url $VLLM_URL --model '$MODEL' --num_queries 15 --concurrency $CONCURRENCY --output $SCRIPT_DIR/traces/A3_concurrent${CONCURRENCY}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A3_concurrent${CONCURRENCY}" \
        --workload_tag A3 \
        --cstate_config c6on \
        --skip_ftrace \
        --interval_ms 250
    sleep 20

    echo "[run_concurrency] === A4 (SWE-Agent) Concurrency ${CONCURRENCY} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/swe_agent_runner.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 10 --max_steps 5 --concurrency $CONCURRENCY --output $SCRIPT_DIR/traces/A4_concurrent${CONCURRENCY}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A4_concurrent${CONCURRENCY}" \
        --workload_tag A4 \
        --cstate_config c6on \
        --skip_ftrace \
        --interval_ms 250
    sleep 20

    echo "[run_concurrency] === A5 (Reflexion MATH) Concurrency ${CONCURRENCY} ==="
    sudo "$PYTHON" "$ORCH" \
        --cmd "$PYTHON $SCRIPT_DIR/workloads/reflexion_math.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 15 --max_trials 3 --concurrency $CONCURRENCY --output $SCRIPT_DIR/traces/A5_concurrent${CONCURRENCY}/workload_traces" \
        --output "$SCRIPT_DIR/traces/A5_concurrent${CONCURRENCY}" \
        --workload_tag A5 \
        --cstate_config c6on \
        --skip_ftrace \
        --interval_ms 250
    sleep 20
done

echo "[run_concurrency] complete. To analyze, run summarize_runs.py and then plot_metrics.py."
