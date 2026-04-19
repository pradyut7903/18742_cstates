#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"

echo "=== Upgrading PyTorch to 2.6 (CUDA 12.4) ==="
$RL_VENV/bin/pip install --force-reinstall torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124 2>&1 | tail -20

echo ""
echo "=== Check versions ==="
$RL_VENV/bin/python -c "import torch; print('torch:', torch.__version__); print('cuda:', torch.cuda.is_available()); print('GPUs:', torch.cuda.device_count())"

echo ""
echo "=== Check GRPOConfig ==="
$RL_VENV/bin/python -c "from trl import GRPOConfig, GRPOTrainer; print('GRPOConfig:', GRPOConfig); print('TRL version:', __import__('trl').__version__)"

echo ""
echo "=== Quick smoke test (2 steps) ==="
rm -rf /tmp/rl_smoke_test
mkdir -p /tmp/rl_smoke_test

$RL_VENV/bin/python /users/sorendu/18742_Profiler/workload/rl_train.py \
    --steps 2 \
    --batch_size 2 \
    --num_generations 2 \
    --max_completion_length 32 \
    --output_dir /tmp/rl_smoke_test \
    2>&1

echo ""
echo "=== Smoke test result ==="
cat /tmp/rl_smoke_test/run_summary.json 2>/dev/null || echo "No summary (check log above)"
