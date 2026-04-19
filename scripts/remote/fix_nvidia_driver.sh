#!/bin/bash
set -e

echo "=== Current lsmod (nouveau and dependencies) ==="
lsmod | grep -E "nouveau|nvidia|drm" | head -20

echo ""
echo "=== Unloading nouveau ==="
# Need to unload in order of dependencies
sudo rmmod drm_display_helper 2>/dev/null || echo "drm_display_helper not loaded or failed"
sudo rmmod nouveau 2>/dev/null && echo "nouveau unloaded" || echo "nouveau unload failed"

echo ""
echo "=== Loading NVIDIA driver ==="
sudo modprobe nvidia && echo "nvidia loaded" || echo "nvidia load FAILED"
sudo modprobe nvidia_uvm && echo "nvidia_uvm loaded" || echo "nvidia_uvm load FAILED"
sudo modprobe nvidia_drm modeset=1 && echo "nvidia_drm loaded" || echo "nvidia_drm load FAILED"

echo ""
echo "=== After loading ==="
lsmod | grep nvidia | head -10
ls /proc/driver/nvidia/ 2>/dev/null && echo "Driver LOADED" || echo "Driver NOT LOADED"
ls /dev/nvidia* 2>/dev/null && echo "Device files present" || echo "No device files"

echo ""
echo "=== Test CUDA with Python ==="
/proj/cpu-utilization-PG0/rl_venv/bin/python -c "
import torch
print('torch:', torch.__version__)
print('cuda available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU count:', torch.cuda.device_count())
    for i in range(torch.cuda.device_count()):
        print(f'  GPU {i}:', torch.cuda.get_device_name(i))
" 2>&1

echo ""
echo "Done!"
