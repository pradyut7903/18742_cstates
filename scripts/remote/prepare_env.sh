#!/bin/bash
RL_VENV="/proj/cpu-utilization-PG0/rl_venv"
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"

echo "=== Fixing numpy version (trl 0.9.6 requires numpy<2.0) ==="
$RL_VENV/bin/pip install "numpy<2.0.0" 2>&1 | tail -5

echo ""
echo "=== Verify numpy version ==="
$RL_VENV/bin/python -c "import numpy; print('numpy:', numpy.__version__)"

echo ""
echo "=== Final CUDA verification ==="
$RL_VENV/bin/python -c "
import torch
print('torch:', torch.__version__)
print('cuda available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU count:', torch.cuda.device_count())
    for i in range(torch.cuda.device_count()):
        print(f'  GPU {i}:', torch.cuda.get_device_name(i))
" 2>&1

echo ""
echo "=== Pre-download model (TinyLlama) ==="
$RL_VENV/bin/python -c "
from transformers import AutoTokenizer, AutoModelForCausalLM
import torch
print('Downloading tokenizer...')
tok = AutoTokenizer.from_pretrained('TinyLlama/TinyLlama-1.1B-Chat-v1.0')
print('Downloading model...')
model = AutoModelForCausalLM.from_pretrained('TinyLlama/TinyLlama-1.1B-Chat-v1.0', torch_dtype=torch.float16)
print('Model downloaded and cached OK')
del model
" 2>&1

echo ""
echo "=== Quick RL smoke test (2 steps) ==="
mkdir -p /tmp/rl_smoke_test
$RL_VENV/bin/python /users/sorendu/18742_Profiler/workload/rl_train.py \
    --steps 2 \
    --batch_size 2 \
    --num_generations 2 \
    --max_completion_length 32 \
    --output_dir /tmp/rl_smoke_test \
    2>&1

echo ""
echo "Smoke test result:"
cat /tmp/rl_smoke_test/run_summary.json 2>/dev/null

echo ""
echo "=== Environment ready! ==="
echo "Run: bash /users/sorendu/run_rl_2x2_experiments.sh"
