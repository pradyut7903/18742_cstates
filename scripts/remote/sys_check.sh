#!/bin/bash
echo "=== OS Version ==="
cat /etc/os-release
echo ""
echo "=== Kernel ==="
uname -a
echo ""
echo "=== Available nvidia packages ==="
apt-cache search nvidia 2>/dev/null | grep -i "nvidia-driver" | head -15
echo ""
echo "=== CUDA packages available ==="
apt-cache search cuda-toolkit 2>/dev/null | head -10
echo ""
echo "=== Checking apt sources ==="
cat /etc/apt/sources.list | grep -v "^#" | grep -v "^$" | head -10
ls /etc/apt/sources.list.d/ | head -10
