#!/bin/bash
echo "=== NVIDIA Driver check ==="
cat /proc/driver/nvidia/version 2>/dev/null || echo "no driver version file"
ls /proc/driver/nvidia/ 2>/dev/null || echo "no nvidia driver proc"

echo ""
echo "=== Module check ==="
lsmod | grep nvidia | head -10

echo ""
echo "=== Library paths ==="
find /usr -name "libcuda*" -type f 2>/dev/null | head -5
find /usr -name "libcudart*" -type f 2>/dev/null | head -5
ldconfig -p 2>/dev/null | grep cuda | head -10

echo ""
echo "=== CUDA toolkit ==="
find / -name "nvcc" -type f 2>/dev/null | head -5 &
find / -name "libcudart.so*" -type f 2>/dev/null | head -5 &
wait

echo ""
echo "=== Network packages ==="
dpkg -l 2>/dev/null | grep -E "nvidia|cuda" | head -20

echo ""  
echo "=== Python get-pip availability ==="
python3 -m ensurepip --version 2>&1 || echo "ensurepip not available"
