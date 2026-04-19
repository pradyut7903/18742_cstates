#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"

echo "=== Check libcuda is discoverable ==="
ldconfig -p | grep libcuda
ls -la /usr/lib/x86_64-linux-gnu/libcuda.so* 2>/dev/null

echo ""
echo "=== Force reinstall torch cu124 ==="
$RL_VENV/bin/pip install --force-reinstall torch==2.4.1+cu124 torchvision==0.19.1+cu124 --index-url https://download.pytorch.org/whl/cu124 2>&1 | tail -15

echo ""
echo "=== Check installed torch version ==="
$RL_VENV/bin/python -c "import torch; print(torch.__version__)"

echo ""
echo "=== Test with explicit LD_LIBRARY_PATH ==="
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
$RL_VENV/bin/python -c "
import os
import torch
print('torch:', torch.__version__)
print('CUDA compiled:', torch.version.cuda)
print('LD_LIBRARY_PATH:', os.environ.get('LD_LIBRARY_PATH', 'not set'))
print('cuda available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPUs:', torch.cuda.device_count())
    for i in range(torch.cuda.device_count()):
        print(f'  GPU {i}:', torch.cuda.get_device_name(i))
" 2>&1

echo ""
echo "=== Also test without venv python with LD_LIBRARY_PATH ==="
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
$RL_VENV/bin/python -c "
import ctypes
try:
    libcuda = ctypes.CDLL('libcuda.so.1')
    print('libcuda.so.1 loaded OK')
except Exception as e:
    print('libcuda.so.1 FAILED:', e)
try:
    libcudart = ctypes.CDLL('libcudart.so.12')
    print('libcudart.so.12 loaded OK')
except Exception as e:
    print('libcudart.so.12 FAILED:', e)
" 2>&1
