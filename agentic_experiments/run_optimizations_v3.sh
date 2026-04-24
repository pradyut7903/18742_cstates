#!/usr/bin/env bash
set -euo pipefail

VLLM_URL="http://localhost:8000"
MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$HOME/agentic_venv/bin/python3"
ORCH="$SCRIPT_DIR/profiling/profiling_orchestrator.py"
CONCURRENCY=8
TRACES_DIR="$SCRIPT_DIR/traces_v3"

cd "$SCRIPT_DIR"
sudo bash "$SCRIPT_DIR/c6_enable.sh"
mkdir -p "$TRACES_DIR"

echo "================================================================="
echo " RUNNING BASELINE (Unoptimized)"
echo "================================================================="
sudo "$PYTHON" "$ORCH" \
    --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 40 --max_steps 6 --concurrency $CONCURRENCY --output $TRACES_DIR/Opt_Baseline/workload_traces" \
    --output "$TRACES_DIR/Opt_Baseline" \
    --workload_tag "A1_Baseline" \
    --cstate_config c6on \
    --skip_ftrace \
    --interval_ms 250
sleep 15

echo "================================================================="
echo " RUNNING APPROACH A (QoS Hinting)"
echo "================================================================="
sudo "$PYTHON" "$ORCH" \
    --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 40 --max_steps 6 --concurrency $CONCURRENCY --enable_qos --output $TRACES_DIR/Opt_ApproachA/workload_traces" \
    --output "$TRACES_DIR/Opt_ApproachA" \
    --workload_tag "A1_AppA_QoS" \
    --cstate_config c6on \
    --skip_ftrace \
    --interval_ms 250
sleep 15

echo "================================================================="
echo " RUNNING APPROACH C (Batch Alignment)"
echo "================================================================="
sudo "$PYTHON" "$ORCH" \
    --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 40 --max_steps 6 --concurrency $CONCURRENCY --enable_aligner --output $TRACES_DIR/Opt_ApproachC/workload_traces" \
    --output "$TRACES_DIR/Opt_ApproachC" \
    --workload_tag "A1_AppC_Align" \
    --cstate_config c6on \
    --skip_ftrace \
    --interval_ms 250
sleep 15

echo "================================================================="
echo " RUNNING APPROACH A+C (QoS + Alignment)"
echo "================================================================="
sudo "$PYTHON" "$ORCH" \
    --cmd "$PYTHON $SCRIPT_DIR/workloads/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 40 --max_steps 6 --concurrency $CONCURRENCY --enable_qos --enable_aligner --output $TRACES_DIR/Opt_ApproachAC/workload_traces" \
    --output "$TRACES_DIR/Opt_ApproachAC" \
    --workload_tag "A1_AppAC_Both" \
    --cstate_config c6on \
    --skip_ftrace \
    --interval_ms 250
sleep 15

echo "Done! Run summarize_runs.py next."
