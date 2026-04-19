#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"

echo "=== Current driver version ==="
cat /proc/driver/nvidia/version 2>/dev/null | head -2
lsmod | grep nvidia | head -5

echo ""
echo "=== Ensuring nvidia_uvm is loaded ==="
sudo modprobe nvidia_uvm 2>&1 || echo "nvidia_uvm status unclear"
ls /dev/nvidia* 2>/dev/null | head -5

echo ""
echo "=== Removing PyTorch cu124 ==="
$RL_VENV/bin/pip uninstall -y torch torchvision 2>&1 | tail -5
# Remove bundled CUDA runtime packages
$RL_VENV/bin/pip uninstall -y $(pip list 2>/dev/null | grep nvidia | awk '{print $1}' | tr '\n' ' ') 2>&1 | tail -5 || true

echo ""
echo "=== Installing PyTorch cu121 (compatible with driver 535, CUDA 12.2) ==="
$RL_VENV/bin/pip install torch==2.4.1 torchvision==0.19.1 --index-url https://download.pytorch.org/whl/cu121 2>&1 | tail -15

echo ""
echo "=== Testing CUDA ==="
$RL_VENV/bin/python -c "
import torch
print('torch:', torch.__version__)
print('cuda available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU count:', torch.cuda.device_count())
    for i in range(torch.cuda.device_count()):
        props = torch.cuda.get_device_properties(i)
        print(f'  GPU {i}: {props.name} ({props.total_memory // 1024**3} GB)')
" 2>&1

echo ""
echo "Done!"
