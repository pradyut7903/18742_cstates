#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"

echo "=== NVIDIA Driver Status ==="
ls /proc/driver/nvidia/ 2>/dev/null && echo "Driver LOADED" || echo "Driver NOT LOADED"
lsmod | grep nvidia | head -5

echo ""
echo "=== Try to load nvidia modules ==="
sudo modprobe nvidia 2>&1 || echo "modprobe nvidia failed"
sudo modprobe nvidia_uvm 2>&1 || echo "modprobe nvidia_uvm failed"

echo ""
echo "=== After modprobe ==="
ls /proc/driver/nvidia/ 2>/dev/null && echo "Driver LOADED" || echo "Driver STILL NOT LOADED"
lsmod | grep nvidia | head -5

echo ""
echo "=== Python packages test ==="
$RL_VENV/bin/python -c "import torch; print('torch:', torch.__version__); print('cuda:', torch.cuda.is_available()); print('gpus:', torch.cuda.device_count())" 2>&1
$RL_VENV/bin/python -c "import trl; print('trl:', trl.__version__)" 2>&1
$RL_VENV/bin/python -c "import transformers; print('transformers:', transformers.__version__)" 2>&1
$RL_VENV/bin/python -c "import peft; print('peft:', peft.__version__)" 2>&1
$RL_VENV/bin/python -c "import datasets; print('datasets:', datasets.__version__)" 2>&1
$RL_VENV/bin/python -c "import accelerate; print('accelerate:', accelerate.__version__)" 2>&1

echo ""
echo "=== NVIDIA driver version in packages ==="
ls $RL_VENV/lib/python3.12/site-packages/nvidia/ 2>/dev/null | head -20
