#!/usr/bin/env bash
# =============================================================================
# start_vllm.sh — Start vLLM server for agentic workload experiments
#
# Starts vLLM with the OpenAI-compatible API server.
# Waits until the server is healthy before returning.
#
# Usage:
#   bash start_vllm.sh [--model MODEL] [--port PORT] [--tp TP_SIZE]
# =============================================================================
set -euo pipefail

MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
PORT=8000
TP=1                     # Tensor parallelism: 1 for single GPU, 4 for 4xV100
GPU_MEM_UTIL=0.85
MAX_MODEL_LEN=2048
VENV="$HOME/agentic_venv"

while [[ $# -gt 0 ]]; do
    case $1 in
        --model) MODEL="$2"; shift 2;;
        --port)  PORT="$2";  shift 2;;
        --tp)    TP="$2";    shift 2;;
        *) echo "Unknown arg: $1"; exit 1;;
    esac
done

PYTHON="$VENV/bin/python3"
LOG_FILE="/tmp/vllm_server_${PORT}.log"

echo "[start_vllm] Model:  $MODEL"
echo "[start_vllm] Port:   $PORT"
echo "[start_vllm] TP:     $TP"
echo "[start_vllm] MaxLen: $MAX_MODEL_LEN"
echo "[start_vllm] Log:    $LOG_FILE"

# Kill any existing vllm on this port
if lsof -ti:$PORT > /dev/null 2>&1; then
    echo "[start_vllm] Killing existing process on port $PORT"
    kill $(lsof -ti:$PORT) 2>/dev/null || true
    sleep 3
fi

# Start vllm server in background
nohup "$PYTHON" -m vllm.entrypoints.openai.api_server \
    --model "$MODEL" \
    --port "$PORT" \
    --tensor-parallel-size "$TP" \
    --gpu-memory-utilization "$GPU_MEM_UTIL" \
    --max-model-len "$MAX_MODEL_LEN" \
    --enable-prefix-caching \
    --no-enable-log-requests \
    > "$LOG_FILE" 2>&1 &

VLLM_PID=$!
echo "[start_vllm] vLLM started (PID=$VLLM_PID)"
echo "$VLLM_PID" > /tmp/vllm_server.pid

# Wait for health check
echo "[start_vllm] Waiting for server to become healthy..."
for i in $(seq 1 60); do
    if curl -sf "http://localhost:$PORT/health" > /dev/null 2>&1; then
        echo "[start_vllm] Server is healthy after ${i}s"
        echo "[start_vllm] API endpoint: http://localhost:$PORT/v1"
        break
    fi
    echo "[start_vllm] Still waiting... ($i/60)"
    sleep 5
done

# Final check
if ! curl -sf "http://localhost:$PORT/health" > /dev/null 2>&1; then
    echo "[start_vllm] ERROR: Server did not become healthy"
    echo "[start_vllm] Check log: $LOG_FILE"
    exit 1
fi

echo "[start_vllm] Ready. To stop: kill \$(cat /tmp/vllm_server.pid)"
