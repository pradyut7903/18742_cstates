#!/bin/bash
set -e

echo "=== Unloading current NVIDIA driver ==="
sudo rmmod nvidia_drm 2>/dev/null || true
sudo rmmod nvidia_uvm 2>/dev/null || true
sudo rmmod nvidia_modeset 2>/dev/null || true
sudo rmmod nvidia 2>/dev/null || true

echo ""
echo "=== Installing nvidia-driver-550 ==="
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y nvidia-driver-550 2>&1 | tail -20

echo ""
echo "=== Loading new driver ==="
sudo modprobe nvidia && echo "nvidia 550 loaded" || echo "nvidia load FAILED"
sudo modprobe nvidia_uvm && echo "nvidia_uvm loaded" || echo "nvidia_uvm FAILED"

echo ""
echo "=== Check /proc/driver/nvidia/version ==="
cat /proc/driver/nvidia/version 2>/dev/null || echo "no version file"
ls /dev/nvidia* 2>/dev/null || echo "no nvidia devices"

echo ""
echo "=== Test CUDA ==="
/proj/cpu-utilization-PG0/rl_venv/bin/python -c "
import torch
print('torch:', torch.__version__)
print('cuda available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU count:', torch.cuda.device_count())
    for i in range(torch.cuda.device_count()):
        print(f'  GPU {i}:', torch.cuda.get_device_name(i))
" 2>&1
