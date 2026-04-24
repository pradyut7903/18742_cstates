#!/bin/bash
set -e

echo "=== System Setup ==="
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3-venv trace-cmd linux-tools-common linux-perf sysstat numactl curl

echo "=== vLLM venv ==="
VLLM_VENV="$HOME/vllm_venv"
python3 -m venv "$VLLM_VENV"
"$VLLM_VENV/bin/pip" install --upgrade pip
"$VLLM_VENV/bin/pip" install vllm --extra-index-url https://download.pytorch.org/whl/cu118

echo "=== Agentic venv ==="
AGENTIC_VENV="$HOME/agentic_venv"
python3 -m venv "$AGENTIC_VENV"
"$AGENTIC_VENV/bin/pip" install --upgrade pip
"$AGENTIC_VENV/bin/pip" install openai faiss-cpu sentence-transformers requests beautifulsoup4 numpy psutil pandas matplotlib seaborn

echo "=== Done ==="
