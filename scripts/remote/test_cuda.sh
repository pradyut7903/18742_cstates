#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"

echo "=== nvidia-smi ==="
which nvidia-smi 2>/dev/null && nvidia-smi 2>&1 || {
    find /usr -name "nvidia-smi" -type f 2>/dev/null
    /usr/bin/nvidia-smi 2>/dev/null || echo "nvidia-smi not found"
}

echo ""
echo "=== Environment check ==="
echo "CUDA_VISIBLE_DEVICES: ${CUDA_VISIBLE_DEVICES:-not set}"
echo "LD_LIBRARY_PATH: ${LD_LIBRARY_PATH:-not set}"

echo ""
echo "=== Driver version ==="
cat /proc/driver/nvidia/version | head -2

echo ""
echo "=== lsmod nvidia ==="
lsmod | grep nvidia

echo ""
echo "=== Reinstall PyTorch cu124 (driver 580 supports CUDA 12.8) ==="
$RL_VENV/bin/pip install torch==2.4.1 torchvision==0.19.1 --index-url https://download.pytorch.org/whl/cu124 2>&1 | tail -10

echo ""
echo "=== CUDA Test ==="
unset CUDA_VISIBLE_DEVICES
$RL_VENV/bin/python -c "
import os
# Ensure no CUDA device hiding
if 'CUDA_VISIBLE_DEVICES' in os.environ:
    del os.environ['CUDA_VISIBLE_DEVICES']
import torch
print('torch version:', torch.__version__)
print('CUDA compiled version:', torch.version.cuda)
try:
    available = torch.cuda.is_available()
    print('cuda available:', available)
    if available:
        print('GPU count:', torch.cuda.device_count())
        for i in range(torch.cuda.device_count()):
            props = torch.cuda.get_device_properties(i)
            print(f'  GPU {i}: {props.name} ({props.total_memory // 1024**3} GB)')
    else:
        # Try to get more info
        torch.cuda.init()
except Exception as e:
    print('Exception:', type(e).__name__, str(e))
" 2>&1

echo ""
echo "=== Check libcuda.so location ==="
find / -name "libcuda.so*" -type f 2>/dev/null | head -5
ldconfig -p 2>/dev/null | grep libcuda
