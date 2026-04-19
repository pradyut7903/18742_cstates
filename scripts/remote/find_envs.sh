#!/bin/bash
echo "=== Looking for rl_venv or env with trl ==="
for venv_dir in /proj/cpu-utilization-PG0/gan_venv /proj/cpu-utilization-PG0/gnn_venv; do
  echo "--- $venv_dir ---"
  ls $venv_dir/bin/ 2>/dev/null | head -10
  $venv_dir/bin/python -c "import trl; print('trl:', trl.__version__)" 2>&1 || echo "no trl"
  $venv_dir/bin/python -c "import torch; print('torch:', torch.__version__)" 2>&1 || echo "no torch"
done

echo ""
echo "=== rdettmar conda envs ==="
ls /users/rdettmar/miniconda3/envs/ 2>/dev/null

echo ""
echo "=== What python3 versions exist ==="
ls /usr/bin/python* 2>/dev/null
ls /usr/local/bin/python* 2>/dev/null

echo ""
echo "=== Apt package check for python3.10 ==="
dpkg -l python3.10 2>/dev/null | tail -3
dpkg -l python3-venv 2>/dev/null | tail -3
