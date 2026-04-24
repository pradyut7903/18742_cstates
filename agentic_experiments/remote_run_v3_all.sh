#!/usr/bin/env bash
# Full V3 experiment pipeline for CloudLab (run from agentic_experiments/).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON="$HOME/agentic_venv/bin/python3"
VLLM_LOG="$SCRIPT_DIR/vllm_server_8000.log"

echo "=== [remote_run_v3] SCRIPT_DIR=$SCRIPT_DIR ==="

if [[ ! -x "$PYTHON" ]]; then
  echo "=== [remote_run_v3] Creating venv and installing deps ==="
  bash "$SCRIPT_DIR/setup_env.sh"
fi

echo "=== [remote_run_v3] Analysis plot dependencies ==="
"$HOME/agentic_venv/bin/pip" install -q pandas matplotlib seaborn || true

echo "=== [remote_run_v3] System headers for vLLM/Triton JIT (Python.h) ==="
if ! dpkg -s python3-dev >/dev/null 2>&1; then
  sudo apt-get update -qq
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3-dev build-essential
fi

echo "=== [remote_run_v3] Fresh traces_v3 ==="
sudo rm -rf "$SCRIPT_DIR/traces_v3"
mkdir -p "$SCRIPT_DIR/traces_v3"

echo "=== [remote_run_v3] Stopping any vLLM on 8000 ==="
if command -v lsof >/dev/null 2>&1; then
  lsof -ti:8000 | xargs -r kill -9 || true
else
  fuser -k 8000/tcp 2>/dev/null || true
fi
sleep 2

echo "=== [remote_run_v3] Starting vLLM (background) ==="
: >"$VLLM_LOG"
# --enforce-eager avoids torch.compile on nodes without python3-dev (Python.h); V100 cc7.0 works reliably.
nohup "$HOME/agentic_venv/bin/python3" -m vllm.entrypoints.openai.api_server \
  --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
  --port 8000 \
  --tensor-parallel-size 1 \
  --gpu-memory-utilization 0.75 \
  --max-model-len 2048 \
  --enforce-eager \
  --enable-prefix-caching \
  --no-enable-log-requests \
  >"$VLLM_LOG" 2>&1 &
echo $! >"$SCRIPT_DIR/vllm_server.pid"

echo "=== [remote_run_v3] Waiting for /health ==="
for i in $(seq 1 120); do
  if curl -sf "http://localhost:8000/health" >/dev/null 2>&1; then
    echo "=== [remote_run_v3] vLLM healthy after ${i}s ==="
    break
  fi
  if [[ $i -eq 120 ]]; then
    echo "=== [remote_run_v3] ERROR: vLLM did not become healthy ==="
    tail -n 80 "$VLLM_LOG" || true
    exit 1
  fi
  sleep 5
done

echo "=== [remote_run_v3] Part 1: concurrency sweep (A1) ==="
sudo bash "$SCRIPT_DIR/run_concurrency_v3.sh"

echo "=== [remote_run_v3] Part 2: optimizations (concurrency=8) ==="
sudo bash "$SCRIPT_DIR/run_optimizations_v3.sh"

echo "=== [remote_run_v3] Part 3: summarize + plots ==="
rm -rf "$SCRIPT_DIR/analysis/results_v3"
mkdir -p "$SCRIPT_DIR/analysis/results_v3/plots"

"$PYTHON" "$SCRIPT_DIR/analysis/summarize_runs.py" \
  --traces_dir "$SCRIPT_DIR/traces_v3/" \
  --output "$SCRIPT_DIR/analysis/results_v3/"

"$PYTHON" "$SCRIPT_DIR/analysis/plot_metrics.py" \
  --input "$SCRIPT_DIR/analysis/results_v3/summary_table.csv" \
  --output_dir "$SCRIPT_DIR/analysis/results_v3/plots"

echo "=== [remote_run_v3] DONE ==="
ls -la "$SCRIPT_DIR/traces_v3"
ls -la "$SCRIPT_DIR/analysis/results_v3/plots"
