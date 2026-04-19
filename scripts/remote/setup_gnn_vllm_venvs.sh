#!/bin/bash
# Setup GNN venv (Python 3.12) and vLLM venv (Python 3.12) on V100 node.
# GAN uses existing rl_venv (torch + torchvision already present).
#
# Run as: bash setup_gnn_vllm_venvs.sh
# Expects: Python 3.12, LD_LIBRARY_PATH set
set -e

export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:/usr/local/cuda-12.4/lib64:${LD_LIBRARY_PATH:-}"
export PATH="/usr/local/cuda-12.4/bin:${PATH}"

PROJ="/proj/cpu-utilization-PG0"
GNN_VENV="$PROJ/gnn_venv_v2"
VLLM_VENV="$PROJ/vllm_venv_v2"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

# ============================================================
# 1. GNN venv — torch_geometric + ogb
# ============================================================
log "=== Creating GNN venv ==="
if [ ! -d "$GNN_VENV" ]; then
    python3 -m venv "$GNN_VENV"
fi
$GNN_VENV/bin/pip install --upgrade pip --quiet

log "Installing PyTorch 2.6.0+cu124 in GNN venv..."
$GNN_VENV/bin/pip install torch==2.6.0+cu124 torchvision==0.21.0+cu124 \
    --index-url https://download.pytorch.org/whl/cu124 \
    --quiet 2>&1 | tail -5

log "Installing torch_geometric extensions..."
$GNN_VENV/bin/pip install torch_geometric \
    torch_scatter torch_sparse torch_cluster torch_spline_conv \
    -f https://data.pyg.org/whl/torch-2.6.0+cu124.html \
    --quiet 2>&1 | tail -5

log "Installing ogb..."
$GNN_VENV/bin/pip install ogb --quiet 2>&1 | tail -3

log "GNN venv smoke test..."
$GNN_VENV/bin/python -c "
import torch, torch_geometric, ogb
from ogb.nodeproppred import PygNodePropPredDataset
print('torch:', torch.__version__)
print('torch_geometric:', torch_geometric.__version__)
print('ogb:', ogb.__version__)
print('CUDA:', torch.cuda.is_available())
"

log "=== GNN venv ready ==="

# ============================================================
# 2. vLLM venv
# ============================================================
log "=== Creating vLLM venv ==="
if [ ! -d "$VLLM_VENV" ]; then
    python3 -m venv "$VLLM_VENV"
fi
$VLLM_VENV/bin/pip install --upgrade pip --quiet

log "Installing vllm (this takes ~10-15 min)..."
# V100 is sm_70; recent vllm supports it. Use a specific version for reproducibility.
$VLLM_VENV/bin/pip install vllm --quiet 2>&1 | tail -10

log "Installing transformers + requests (for load generator)..."
$VLLM_VENV/bin/pip install transformers requests aiohttp --quiet 2>&1 | tail -3

log "vLLM smoke test..."
$VLLM_VENV/bin/python -c "
import vllm, torch
print('vllm:', vllm.__version__)
print('torch:', torch.__version__)
print('CUDA:', torch.cuda.is_available())
"

log "=== vLLM venv ready ==="
log "ALL SETUP COMPLETE"
