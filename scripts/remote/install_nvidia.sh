#!/bin/bash
set -e

echo "=== System info ==="
uname -a
cat /etc/os-release | head -5
lspci | grep -i nvidia

echo ""
echo "=== Checking available nvidia packages ==="
apt-cache search nvidia-driver 2>/dev/null | grep -E "^nvidia-driver-[0-9]" | head -10
apt-cache search cuda 2>/dev/null | grep -E "^cuda" | head -10

echo ""
echo "=== Installing NVIDIA driver ==="
# Update apt
sudo apt-get update -qq 2>&1 | tail -5

# Check which nvidia drivers are available and install the recommended one
ubuntu-drivers devices 2>/dev/null | head -10 || echo "ubuntu-drivers not available"

# Try to install nvidia-driver-535 or similar
sudo apt-get install -y --no-install-recommends nvidia-driver-535 2>&1 | tail -20 || \
sudo apt-get install -y --no-install-recommends nvidia-driver-525 2>&1 | tail -20 || \
sudo apt-get install -y --no-install-recommends nvidia-driver-515 2>&1 | tail -20 || \
echo "Could not install via apt"
