#!/bin/bash
echo "=== Python pip check ==="
python3 -m pip --version 2>&1
echo ""
echo "=== CUDA check ==="
dpkg -l 2>/dev/null | grep -i cuda | head -10
ls /usr/local/ 2>/dev/null | grep cuda
which nvcc 2>/dev/null || echo "nvcc not in PATH"
ls /usr/bin/nvidia* 2>/dev/null | head -5
echo ""
echo "=== Conda check ==="
ls /opt/conda/ 2>/dev/null | head -5
ls /opt/miniconda3/ 2>/dev/null | head -5
ls ~/miniconda3/ 2>/dev/null | head -5
ls /users/rdettmar/miniconda3/envs/ 2>/dev/null | head -10
echo ""
echo "=== Virtual Envs in proj ==="
find /proj/cpu-utilization-PG0/ -maxdepth 3 -name "pyvenv.cfg" 2>/dev/null
find /proj/cpu-utilization-PG0/ -maxdepth 2 -name "activate" 2>/dev/null | head -10
echo ""
echo "=== Disk space ==="
df -h /users/sorendu/ /proj/cpu-utilization-PG0/ 2>/dev/null
