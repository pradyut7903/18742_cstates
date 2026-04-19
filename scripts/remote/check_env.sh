#!/bin/bash
echo "=== Python Environment Check ==="
python3 -c "import torch; print('torch:', torch.__version__)" 2>&1 || echo "torch: NOT FOUND"
python3 -c "import trl; print('trl:', trl.__version__)" 2>&1 || echo "trl: NOT FOUND"
python3 -c "import transformers; print('transformers:', transformers.__version__)" 2>&1 || echo "transformers: NOT FOUND"
python3 -c "import peft; print('peft:', peft.__version__)" 2>&1 || echo "peft: NOT FOUND"
python3 -c "import datasets; print('datasets:', datasets.__version__)" 2>&1 || echo "datasets: NOT FOUND"
echo ""
echo "=== CPU Info ==="
lscpu | grep -E "Model name|Socket|Core|Thread" 2>/dev/null | head -10
echo ""
echo "=== C-state Info ==="
ls /sys/devices/system/cpu/cpu0/cpuidle/ 2>/dev/null
for s in /sys/devices/system/cpu/cpu0/cpuidle/state*; do
  echo "$s: name=$(cat $s/name 2>/dev/null) disabled=$(cat $s/disable 2>/dev/null)"
done
echo ""
echo "=== RAPL Access ==="
ls /sys/class/powercap/intel-rapl* 2>/dev/null | head -5 || echo "No RAPL access"
echo ""
echo "=== Sudo Check ==="
sudo -n echo "sudo works" 2>&1 || echo "sudo needs password"
