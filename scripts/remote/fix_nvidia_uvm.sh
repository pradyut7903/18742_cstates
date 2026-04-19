#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"

echo "=== DKMS status ==="
dkms status 2>/dev/null | head -10

echo ""
echo "=== What nvidia modules exist in DKMS ==="
ls /lib/modules/$(uname -r)/updates/dkms/ | grep nvidia | head -10

echo ""
echo "=== Reload all nvidia modules fresh ==="
sudo rmmod nvidia_drm 2>/dev/null || true
sudo rmmod nvidia_modeset 2>/dev/null || true
sudo rmmod nvidia_uvm 2>/dev/null || true
sudo rmmod nvidia 2>/dev/null || true

echo "Loading nvidia 535 explicitly..."
sudo insmod /lib/modules/$(uname -r)/updates/dkms/nvidia.ko.zst 2>&1 || sudo modprobe nvidia 2>&1
sudo insmod /lib/modules/$(uname -r)/updates/dkms/nvidia-uvm.ko.zst 2>&1 || sudo modprobe nvidia_uvm 2>&1
sudo insmod /lib/modules/$(uname -r)/updates/dkms/nvidia-modeset.ko.zst 2>&1 || sudo modprobe nvidia_modeset 2>&1
sudo insmod /lib/modules/$(uname -r)/updates/dkms/nvidia-drm.ko.zst 2>&1 || sudo modprobe nvidia_drm 2>&1

echo ""
echo "=== Module status ==="
lsmod | grep nvidia | head -10

echo ""
echo "=== Driver version ==="
cat /proc/driver/nvidia/version 2>/dev/null | head -2

echo ""
echo "=== Device files ==="
ls -la /dev/nvidia* 2>/dev/null

echo ""
echo "=== Try creating missing device files ==="
nvidia-modprobe -u 2>/dev/null || echo "nvidia-modprobe not available"
ls /usr/bin/nvidia-modprobe 2>/dev/null && sudo /usr/bin/nvidia-modprobe -u || echo "trying direct"
ls -la /dev/nvidia-uvm* 2>/dev/null || echo "no nvidia-uvm device"

echo ""
echo "=== Test CUDA ==="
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
