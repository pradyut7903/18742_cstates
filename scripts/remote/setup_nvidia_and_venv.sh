#!/bin/bash
set -e

echo "============================================"
echo "Step 1: Install NVIDIA Driver 535"
echo "============================================"
sudo apt-get update -qq 2>&1 | tail -3
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y nvidia-driver-535 2>&1 | tail -20

echo ""
echo "============================================"
echo "Step 2: Load NVIDIA kernel module"
echo "============================================"
sudo modprobe nvidia 2>&1 || echo "WARNING: modprobe nvidia failed - may need reboot"
sudo modprobe nvidia_uvm 2>&1 || echo "WARNING: modprobe nvidia_uvm failed"
sudo modprobe nvidia_modeset 2>&1 || true

# Check if it worked
ls /proc/driver/nvidia/ 2>/dev/null && echo "NVIDIA driver loaded!" || echo "Driver not loaded yet"

echo ""
echo "============================================"
echo "Step 3: Install get-pip.py for Python 3.12"
echo "============================================"
# Check if pip is needed
python3 -m pip --version 2>/dev/null || {
    curl -sS https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip.py
    sudo python3 /tmp/get-pip.py 2>&1 | tail -5
}

echo ""
echo "============================================"
echo "Step 4: Install python3-venv"
echo "============================================"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3.12-venv 2>&1 | tail -5

echo ""
echo "============================================"
echo "Step 5: Create RL venv"
echo "============================================"
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"
if [ ! -d "$RL_VENV" ]; then
    python3 -m venv "$RL_VENV"
    echo "RL venv created at $RL_VENV"
else
    echo "RL venv already exists at $RL_VENV"
fi

echo ""
echo "============================================"
echo "Step 6: Install Python packages in RL venv"
echo "============================================"
"$RL_VENV/bin/pip" install --upgrade pip 2>&1 | tail -3

# Install PyTorch with CUDA 12.4 support (for V100 - CUDA compute 7.0)
echo "Installing PyTorch 2.4.1 with CUDA 12.4..."
"$RL_VENV/bin/pip" install torch==2.4.1 torchvision==0.19.1 --index-url https://download.pytorch.org/whl/cu124 2>&1 | tail -10

echo "Installing TRL and related packages..."
"$RL_VENV/bin/pip" install trl==0.9.6 transformers peft datasets accelerate 2>&1 | tail -10

echo ""
echo "============================================"
echo "Verification"
echo "============================================"
"$RL_VENV/bin/python" -c "import torch; print('torch:', torch.__version__); print('cuda available:', torch.cuda.is_available())" 2>&1
"$RL_VENV/bin/python" -c "import trl; print('trl:', trl.__version__)" 2>&1
"$RL_VENV/bin/python" -c "import transformers; print('transformers:', transformers.__version__)" 2>&1
"$RL_VENV/bin/python" -c "import peft; print('peft:', peft.__version__)" 2>&1
echo "Setup complete!"
