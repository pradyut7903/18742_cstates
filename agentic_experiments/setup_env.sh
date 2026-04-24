#!/usr/bin/env bash
# =============================================================================
# setup_env.sh — One-time environment setup for agentic workload profiling
#
# Creates a virtual environment and installs all required Python packages.
# Run this ONCE before starting experiments.
#
# Usage:
#   bash setup_env.sh
# =============================================================================
set -euo pipefail

VENV="$HOME/agentic_venv"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "=== Agentic Workload Environment Setup ==="
echo "Virtual env: $VENV"

# ---- Create venv ----
if [ ! -d "$VENV" ]; then
    echo "Creating virtual environment..."
    "$PYTHON_BIN" -m venv "$VENV"
else
    echo "Virtual environment already exists: $VENV"
fi

PIP="$VENV/bin/pip"

echo ""
echo "=== Installing Python packages ==="

# Upgrade pip
"$PIP" install --upgrade pip wheel setuptools

# Core: vLLM (already installed system-wide or install here)
# If vLLM is already in a separate venv, we link to it or install into this one
echo "[1/6] Installing vLLM (this may take a while)..."
"$PIP" install vllm --extra-index-url https://download.pytorch.org/whl/cu118 || \
    echo "WARNING: vLLM install failed. If you have it in another venv, set PYTHON_BIN accordingly."

# OpenAI client (for vLLM OpenAI-compatible API)
echo "[2/6] Installing openai..."
"$PIP" install "openai>=1.0"

# FAISS for RAG workload (CPU version)
echo "[3/6] Installing faiss-cpu..."
"$PIP" install faiss-cpu

# Sentence transformers (for real embeddings in RAG)
echo "[4/6] Installing sentence-transformers..."
"$PIP" install sentence-transformers

# Web scraping for LangChain QA workload
echo "[5/6] Installing web tools..."
"$PIP" install requests beautifulsoup4

# Misc utilities
echo "[6/6] Installing numpy, psutil..."
"$PIP" install numpy psutil

echo ""
echo "=== System tools check ==="

check_tool() {
    if command -v "$1" &> /dev/null; then
        echo "  [OK]     $1"
    else
        echo "  [MISSING] $1 — $2"
    fi
}

check_tool "trace-cmd"  "Install: sudo apt-get install trace-cmd"
check_tool "perf"       "Install: sudo apt-get install linux-perf"
check_tool "turbostat"  "Install: sudo apt-get install linux-tools-common"
check_tool "nvidia-smi" "Install CUDA drivers"
check_tool "numastat"   "Install: sudo apt-get install numactl"
check_tool "iostat"     "Install: sudo apt-get install sysstat"
check_tool "curl"       "Install: sudo apt-get install curl"

echo ""
echo "=== RAPL check ==="
if [ -d "/sys/class/powercap/intel-rapl:0" ]; then
    echo "  [OK] RAPL available at /sys/class/powercap/"
else
    echo "  [WARN] RAPL not found. Check: ls /sys/class/powercap/"
fi

echo ""
echo "=== GPU check ==="
if command -v nvidia-smi &> /dev/null; then
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
else
    echo "  [WARN] nvidia-smi not found"
fi

echo ""
echo "=== C-state check ==="
if [ -d "/sys/devices/system/cpu/cpu0/cpuidle" ]; then
    echo "  [OK] cpuidle sysfs available"
    ls /sys/devices/system/cpu/cpu0/cpuidle/ | head -5
else
    echo "  [WARN] cpuidle sysfs not found"
fi

echo ""
echo "=== Setup complete ==="
echo "Activate with: source $VENV/bin/activate"
echo "Or use directly: $VENV/bin/python3"
