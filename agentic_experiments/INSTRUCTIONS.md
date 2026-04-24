# Agentic Workload Profiling — Run Instructions

This document is the complete guide for running agentic workload profiling experiments on the remote CPU-GPU machine. An agent can follow this end-to-end.

---

## 0. Machine Info

- **Remote host:** `sorendu@c4130-110133.wisc.cloudlab.us` (adjust if different)
- **GPU:** 4× NVIDIA V100
- **CPU:** Intel Xeon (multi-socket, multiple cores)
- **OS:** Linux (assumed Ubuntu 20.04+)

---

## 1. Transfer Files to Remote Machine

From your **local machine**:

```bash
# The entire agentic_experiments folder should be transferred
scp -r ~/Downloads/cstates_master/agentic_experiments \
    sorendu@c4130-110133.wisc.cloudlab.us:~/cstates_master/
```

Or if the repo is already there, just pull:
```bash
ssh sorendu@c4130-110133.wisc.cloudlab.us
cd ~/cstates_master
git pull
```

---

## 2. SSH Into Remote Machine

```bash
ssh sorendu@c4130-110133.wisc.cloudlab.us
cd ~/cstates_master/agentic_experiments
```

---

## 3. Install System Tools (one-time, requires sudo)

```bash
sudo apt-get update
sudo apt-get install -y \
    trace-cmd \
    linux-tools-common \
    linux-tools-$(uname -r) \
    sysstat \
    numactl \
    curl \
    lsof \
    python3-venv \
    python3-pip
```

> **Note:** `linux-tools-$(uname -r)` provides `perf` and `turbostat`.

Verify key tools:
```bash
trace-cmd --version
perf --version
turbostat --version || echo "turbostat: may need: sudo apt-get install linux-tools-common"
nvidia-smi
```

---

## 4. Set Up Python Environment (one-time)

```bash
cd ~/cstates_master/agentic_experiments
bash setup_env.sh
```

This creates `~/agentic_venv/` with all required packages:
- `openai` — vLLM OpenAI API client
- `faiss-cpu` — vector search for RAG workload
- `sentence-transformers` — embeddings for RAG
- `requests`, `beautifulsoup4` — web search for LangChain workload
- `numpy`, `psutil`

> **If vLLM is already installed** in a separate venv (e.g., `~/vllm_venv_v2`), you can skip the vLLM install step and just run:
> ```bash
> PYTHON_BIN=~/vllm_venv_v2/bin/python3 bash setup_env.sh
> ```
> This will use the vLLM venv's Python to create the agentic_venv.
>
> **Alternatively**, just add the missing packages to the existing vLLM venv:
> ```bash
> ~/vllm_venv_v2/bin/pip install faiss-cpu sentence-transformers beautifulsoup4
> # Then in run_experiments.sh, change VENV to ~/vllm_venv_v2
> ```

---

## 5. Choose a Model

We recommend **TinyLlama-1.1B-Chat** for quick experiments (fits on a single V100):

```bash
# Option A: TinyLlama (fast, fits 1 GPU)
MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"

# Option B: Llama-3.1-8B (more realistic, needs TP=4 across all 4 V100s)
MODEL="meta-llama/Meta-Llama-3.1-8B-Instruct"
```

> For Llama-3.1-8B you need a HuggingFace token and model access:
> ```bash
> huggingface-cli login
> ```

---

## 6. Start the vLLM Server

The vLLM server must be running before workloads start.

**Option A — TinyLlama on 1 GPU:**
```bash
bash start_vllm.sh \
    --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
    --port 8000 \
    --tp 1
```

**Option B — Llama-3.1-8B on all 4 V100s:**
```bash
bash start_vllm.sh \
    --model meta-llama/Meta-Llama-3.1-8B-Instruct \
    --port 8000 \
    --tp 4
```

Wait for the output: `[start_vllm] Server is healthy`. This can take 2–5 minutes.

**Verify manually:**
```bash
curl http://localhost:8000/health
# Expected: {"status":"OK"}

curl http://localhost:8000/v1/models
# Expected: JSON with the model listed
```

**Server log:** `tail -f /tmp/vllm_server_8000.log`

---

## 7. Smoke Test (Recommended First Step)

Run a quick end-to-end validation before full experiments:

```bash
bash smoke_test.sh \
    --vllm_url http://localhost:8000 \
    --model TinyLlama/TinyLlama-1.1B-Chat-v1.0
```

Expected output:
```
[smoke_test] vLLM: OK
[smoke_test] A1_ReAct: PASSED
[smoke_test] A2_RAG: PASSED
[smoke_test] A3_LangChain: PASSED
[smoke_test] A4_SWEAgent: PASSED
[smoke_test] A5_Reflexion: PASSED
[smoke_test] test_gpu.csv: 12 lines — OK
[smoke_test] test_rapl.csv: 11 lines — OK
[smoke_test] test_cstate.csv: 11 lines — OK
[smoke_test] test_cpu.csv: 11 lines — OK
[smoke_test] test_mem.csv: 7 lines — OK
```

> If a workload fails, check `traces/smoke_test/<workload>/output.log`.

**Known issues and fixes:**

| Issue | Fix |
|-------|-----|
| `openai.APIConnectionError` | vLLM not running or wrong port |
| `faiss not found` | Run `~/agentic_venv/bin/pip install faiss-cpu` |
| `beautifulsoup4 not found` | Run `~/agentic_venv/bin/pip install beautifulsoup4` |
| `test_rapl.csv: 0 lines` | RAPL not accessible; run with sudo or check: `ls /sys/class/powercap/` |
| `test_gpu.csv: 0 lines` | nvidia-smi not available; check GPU drivers |

---

## 8. Verify C-State Control

Check current C-state status:
```bash
sudo python3 check_cstates.py
```

Test toggling:
```bash
sudo bash c6_disable.sh
sudo python3 check_cstates.py   # should show C6 disabled

sudo bash c6_enable.sh
sudo python3 check_cstates.py   # should show C6 enabled
```

Expected output (c6_disable):
```
[c6_disable] C6 disabled on all 40 cores
[c6_disable] Verified: 40 cores have C6 disabled
```

> **Important:** C-state control requires `sudo`. The experiment runner checks for root.
> 
> If the machine has different C-state numbering (e.g., state2 instead of state3 for C6), check:
> ```bash
> cat /sys/devices/system/cpu/cpu0/cpuidle/state*/name
> ```
> Then edit `c6_disable.sh` and `c6_enable.sh` to use the correct state number.

---

## 9. Run Full Experiments

### 9.1 Standard Run (all 5 workloads × C6on/off × 3 trials = 30 runs)

```bash
sudo bash run_experiments.sh \
    --vllm_url http://localhost:8000 \
    --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
    --trials 3
```

> This takes **several hours** depending on model and workload size. Use `tmux` or `screen`:
> ```bash
> tmux new-session -s agentic_exp
> sudo bash run_experiments.sh ...
> # Detach: Ctrl+B D
> # Reattach: tmux attach -t agentic_exp
> ```

### 9.2 Run Specific Workloads Only

```bash
# Run only RAG and ReAct
sudo bash run_experiments.sh \
    --workloads A1,A2 \
    --trials 2
```

### 9.3 Dry Run (preview commands without executing)

```bash
bash run_experiments.sh --dry_run
```

### 9.4 Without ftrace (if trace-cmd not available)

```bash
sudo bash run_experiments.sh --skip_ftrace
```

---

## 10. Run Individual Workloads Manually

If you want to run a single workload with custom profiling:

### Step 1: Set C-state
```bash
sudo bash c6_disable.sh   # or c6_enable.sh
```

### Step 2: Run workload through orchestrator
```bash
sudo ~/agentic_venv/bin/python3 profiling/profiling_orchestrator.py \
    --cmd "~/agentic_venv/bin/python3 workloads/react_hotpotqa.py \
           --vllm_url http://localhost:8000 \
           --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
           --num_tasks 10 --max_steps 6 \
           --output traces/A1_c6off_trial1/workload_traces" \
    --output traces/A1_c6off_trial1 \
    --workload_tag A1 \
    --cstate_config c6off \
    --interval_ms 250
```

---

## 11. Workload-Specific Notes

### A1 — ReAct + HotpotQA
- Calls Wikipedia API → requires internet access on the remote machine
- If no internet: workloads fall back to `[search error: ...]` observations but continue
- Adjust `--num_tasks` (default 20) and `--max_steps` (default 6)

### A2 — RAG Pipeline (FAISS)
- `--corpus_size` controls how CPU-intensive retrieval is (default: 100000 passages)
- Larger corpus → more C-state opportunities during retrieval
- No internet needed — uses synthetic embeddings by default
- For real embeddings: add `--use_embedder` (downloads a 22MB model on first run)

### A3 — LangChain QA
- Web search requires internet → DuckDuckGo HTML scrape (no API key)
- If no internet: search returns `[Search failed: ...]` but LLM still runs
- `--num_queries` default: 15

### A4 — SWE-Agent (Coding)
- Executes Python code in a subprocess — no sandbox needed
- Code is safe (no file I/O outside /tmp, no network calls)
- `--num_tasks` default: 10, `--max_steps` default: 5

### A5 — Reflexion + MATH
- No external tool calls — all CPU is orchestration Python + LLM calls
- Most reflective (2 LLM calls per failed attempt: solve + critique)
- `--num_tasks` default: 15, `--max_trials` default: 3

---

## 12. Trace Output Structure

Each experiment run produces:

```
traces/<WORKLOAD>_<cstate>_trial<N>/
├── run_metadata.json          # Duration, return code, config
├── config.json                # Orchestrator args
├── cpuidle_before.json        # C-state counters (before run)
├── cpuidle_after.json         # C-state counters (after run)
├── gpu_trace.csv              # GPU power/util @ 250ms
├── rapl_trace.csv             # CPU+DRAM energy @ 250ms
├── cstate_trace.csv           # Per-core C-state delta @ 250ms
├── cpu_trace.csv              # Per-core freq + util @ 250ms
├── memory_trace.csv           # System memory @ 1s
├── idle_events.csv            # Per-CPU idle event durations (ftrace)
├── workload_output.log        # Workload stdout/stderr
├── workload_traces/
│   ├── task_results.json      # Per-task results (accuracy, latency)
│   ├── event_log.jsonl        # Per-event LLM/tool timing log
│   └── summary.json          # Aggregate workload summary
└── [sampler].log              # Sampler error logs
```

---

## 13. Analyze Results

After experiments complete, run the summarizer:

```bash
cd ~/cstates_master/agentic_experiments
mkdir -p analysis/results
~/agentic_venv/bin/python3 analysis/summarize_runs.py \
    --traces_dir traces/ \
    --output analysis/results/
```

Output: `analysis/results/summary_table.csv`

**Columns include:**
- `duration_s` — total run duration
- `gpu_util_avg_pct`, `gpu_idle_pct` — GPU utilization
- `cstate_C6_residency_pct` — C6 residency across all cores
- `energy_power_W_*` — energy from RAPL (CPU + DRAM)
- `llm_calls`, `tool_calls` — per-run agent behavior
- `llm_avg_duration_s`, `tool_avg_duration_s` — latency breakdown
- `mem_used_peak_GB`, `mem_peak_to_avg_ratio` — memory pressure

**Transfer results to local machine:**
```bash
scp -r sorendu@c4130-110133.wisc.cloudlab.us:~/cstates_master/agentic_experiments/traces \
    ~/Downloads/cstates_master/agentic_experiments/

scp sorendu@c4130-110133.wisc.cloudlab.us:~/cstates_master/agentic_experiments/analysis/results/summary_table.csv \
    ~/Downloads/cstates_master/agentic_experiments/analysis/results/
```

---

## 14. Additional Profiling: perf stat

For cache miss / IPC / branch misprediction data, run `perf stat` alongside a workload:

```bash
# Example: profile RAG workload with perf stat
sudo perf stat \
    -e instructions,cycles,cache-misses,cache-references,\
LLC-loads,LLC-load-misses,branch-misses,context-switches,cpu-migrations \
    -I 1000 \
    -o traces/A2_perf_stat.txt \
    -- ~/agentic_venv/bin/python3 workloads/rag_pipeline.py \
        --vllm_url http://localhost:8000 \
        --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
        --num_queries 10 \
        --output traces/A2_perf/workload_traces
```

---

## 15. Additional Profiling: turbostat

For per-core C-state and power with 1-second granularity:

```bash
# Run turbostat in parallel with any workload
sudo turbostat \
    --interval 1 \
    --out traces/A1_turbostat.txt \
    &

# ... run workload ...

kill %1  # Stop turbostat
```

---

## 16. Scaling Experiments (Batch Size Sweep)

For A1 and A2, run with different numbers of concurrent agent requests:

```bash
for BATCH in 1 2 4 8 16; do
    echo "=== Batch size: $BATCH ==="
    sudo ~/agentic_venv/bin/python3 profiling/profiling_orchestrator.py \
        --cmd "~/agentic_venv/bin/python3 workloads/rag_pipeline.py \
               --vllm_url http://localhost:8000 \
               --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
               --num_queries $((BATCH * 5)) \
               --corpus_size 100000 \
               --output traces/A2_batch${BATCH}/workload_traces" \
        --output "traces/A2_batch${BATCH}" \
        --workload_tag A2 \
        --cstate_config c6on
    sleep 30
done
```

---

## 17. Troubleshooting

| Problem | Diagnosis | Fix |
|---------|-----------|-----|
| `Permission denied: /sys/.../disable` | Need root for C-state | Run with `sudo` |
| `[Errno 2] No such file: ftrace_trace.dat` | trace-cmd failed | Add `--skip_ftrace` |
| `Connection refused` on vLLM | Server not up | Check `tail /tmp/vllm_server_8000.log` |
| `CUDA out of memory` | Model too large for 1 GPU | Use `--tp 4` in start_vllm.sh |
| `rapl_trace.csv: 0 rows` | RAPL counter permission | Check: `ls -la /sys/class/powercap/intel-rapl:0/energy_uj` |
| `idle_events.csv: 0 rows` | ftrace buffer empty or short run | Increase workload size |
| `faiss module not found` | Package not installed | `~/agentic_venv/bin/pip install faiss-cpu` |
| Workload exits rc≠0 | Check workload log | `cat traces/<run>/workload_output.log` |
| `openai.RateLimitError` | vLLM overwhelmed | Reduce `--num_tasks` or add `--max_concurrent` |

---

## 18. Experiment Matrix Reference

| ID | Workload | Key Metric | Expected C6 pattern |
|----|----------|-----------|-------------------|
| A1 | ReAct + HotpotQA | GPU idle during tool calls | Long idle windows (Wikipedia latency 0.5–3s) |
| A2 | RAG (FAISS) | CPU retrieval time % | Moderate idle (retrieval 10–100ms) |
| A3 | LangChain QA | CPU vs GPU time split | Mixed (web search 1–5s) |
| A4 | SWE-Agent | Memory spike ratio | Short bursty idle (subprocess exec) |
| A5 | Reflexion | KV-cache growth over trials | Increasing tokens → less GPU idle per step |

---

*End of instructions. All scripts are in `~/cstates_master/agentic_experiments/`.*
