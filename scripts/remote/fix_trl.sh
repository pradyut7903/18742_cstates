#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"

echo "=== Current trl version ==="
$RL_VENV/bin/python -c "import trl; print('trl:', trl.__version__)"

echo ""
echo "=== Upgrading trl to >= 1.0 ==="
$RL_VENV/bin/pip install "trl>=1.0" 2>&1 | tail -20

echo ""
echo "=== Check GRPOConfig availability ==="
$RL_VENV/bin/python -c "from trl import GRPOConfig, GRPOTrainer; print('GRPOConfig OK'); print('trl:', __import__('trl').__version__)"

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
echo "Smoke test result:"
cat /tmp/rl_smoke_test/run_summary.json 2>/dev/null

echo ""
echo "=== All versions ==="
$RL_VENV/bin/pip list 2>/dev/null | grep -E "torch|trl|trans|peft|datasets|accel|numpy"
