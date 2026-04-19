#!/bin/bash
echo "=== GNN venv packages ==="
/proj/cpu-utilization-PG0/gnn_venv/bin/pip list 2>/dev/null | grep -E "torch|cuda|nvidia|trl|transform|peft|accelerate" | head -20

echo ""
echo "=== GAN venv packages ==="
/proj/cpu-utilization-PG0/gan_venv/bin/pip list 2>/dev/null | grep -E "torch|cuda|nvidia|trl|transform|peft|accelerate" | head -20

echo ""
echo "=== GNN venv full torch check ==="
/proj/cpu-utilization-PG0/gnn_venv/bin/python -c "import torch; print('torch version:', torch.__version__); print('cuda available:', torch.cuda.is_available())" 2>&1

echo ""
echo "=== NVIDIA module check ==="
sudo modprobe nvidia 2>&1 || echo "could not load nvidia module"
sudo modprobe nvidia_uvm 2>&1 || echo "could not load nvidia_uvm module"
ls /proc/driver/nvidia/ 2>/dev/null || echo "still no nvidia driver proc"

echo ""
echo "=== Kernel modules available ==="
find /lib/modules/$(uname -r)/ -name "nvidia*" -type f 2>/dev/null | head -10

echo ""
echo "=== DKMS modules ==="
dkms status 2>/dev/null || echo "no dkms"

echo ""
echo "=== apt list for nvidia ==="
apt list --installed 2>/dev/null | grep -i nvidia | head -20
