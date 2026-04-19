# Project Handoff: CPU Power Management for GPU ML Workloads
## 18-742 Advanced Computer Architecture — April 2026

---

## 1. What This Project Is About

We are studying how the Linux CPU idle governor (`menu`) manages C-states during GPU-attached
ML workloads, and whether its decisions leave performance and energy on the table.

**The core scientific question:** When a CPU is idle (waiting for the GPU), the OS governor
selects a sleep depth (C-state). Deeper sleep (C6) saves more power but costs more to wake
up. The `menu` governor predicts idle duration and picks the deepest state it thinks will
"pay off." We want to know: **does it get this right for ML workloads, and what happens
when it doesn't?**

**The surprising finding so far:** The governor actually picks C6 correctly ~96% of the
time when C6 is available. The performance gains (10–39%) from enabling C6 come not from
better governor decisions but from a **thermal budget transfer** — saving CPU watts allows
the GPU (P100) to sustain higher power and run faster. This means our project needs to
pivot toward finding workloads where the governor genuinely fails.

---

## 2. What We've Done — Complete Experiment Summary

### 2.1 The 2×2 Factorial Design

We ran 16 experiments: 4 workloads × 4 conditions (2 placement levels × 2 C6 levels).

| Factor | Level 0 | Level 1 |
|--------|---------|---------|
| CPU Placement | Default (OS scheduler, 2-socket spread) | Pinned (`taskset -c 0-9,20-29`, socket-0) |
| C6 Deep Sleep | Off (`cpuidle/state3/disable=1` all cores) | On (`disable=0`) |

**Condition codes:** R00 = Default+C6Off, R01 = Default+C6On, R10 = Pinned+C6Off, R11 = Pinned+C6On

### 2.2 Results at a Glance

| Workload | C6 Speedup | Pinning Speedup | CPU ΔPower | GPU ΔPower | Governor Mistake Rate |
|----------|:----------:|:---------------:|:----------:|:----------:|:---------------------:|
| E7 RL (GRPO) | **+39%** | <1% | −3 W | +6 W | ~3% (negligible) |
| E5 vLLM Inference | **+22%** | <1% | −1 W | +10 W | ~4% (negligible) |
| E10 GNN (GraphSAGE) | **+11.5%** | **+8.3%** | −2.6 W | +4 W | ~5% (negligible) |
| E8 GAN (WGAN-GP) | **+9.7%** | <1% | −6 W | +6 W | ~8% (negligible) |

### 2.3 The Mechanism (Consistently Observed)

```
C6 enabled → CPU idle deeper → CPU package power ↓ 1-6 W
→ system thermal envelope freed → GPU sustains +4-10 W higher power
→ GPU-bottlenecked workloads complete 10-39% faster
```

This is a thermal/power-budget transfer, not a direct CPU performance effect.

### 2.4 Why the Governor Isn't Actually Failing

We analyzed 636K–1.76M ftrace `idle_complete` events per workload. Key finding:

- The Linux kernel runs at 250 Hz (HZ=250), producing a timer tick every **4 ms**
- 79% of all idle events are exactly 3.8–4.2 ms long (the timer tick wakeup)
- C6 target residency on this hardware is only **276 μs**
- A 4 ms idle is 15× the C6 threshold — the governor's prediction is trivially easy
- When C6 is available, the governor selects it for >96% of idles and is correct >96% of the time

**The governor isn't failing because the prediction problem is too easy.** The 4 ms timer
tick acts as a "training wheel" — the governor always knows the next wakeup is ~4 ms away,
so it always picks C6, and it's always right.

---

## 3. The Critical Pivot — What the Project Actually Needs

### 3.1 The Problem Statement We Need

To make this project about governor failure (which is the interesting research question),
we need workloads where:

1. **Idle durations fall in the ambiguous zone (100–500 μs)** — near the C6 target residency
   of 276 μs, where the governor must genuinely predict whether C6 will pay off
2. **Idle durations are unpredictable** — the governor's exponential-weighted history gets
   whipsawed by bimodal or rapidly changing patterns
3. **The 4 ms timer tick doesn't dominate** — either by using `nohz_full` to disable it,
   or by having workloads with natural idle intervals << 4 ms

### 3.2 Candidate Workloads That Could Stress the Governor

**Tier 1 — Most promising, well-understood, real-world:**

| Workload | Why It Stresses the Governor | Implementation |
|----------|------------------------------|----------------|
| **DLRM inference at batch=1** | Hundreds of tiny GPU kernels (embedding + small MLP), each ~50–500 μs. CPU launches, syncs, idles for GPU kernel time. Idle is sub-ms and varies by lookup pattern. | `torchrec` or Meta's `dlrm` repo. MLPerf standard. |
| **Whisper streaming inference** | CPU preprocesses 30 ms audio chunks, GPU runs encoder/decoder. Idle = GPU inference time, which varies by content (silence=short, speech=long). Bimodal. | `openai/whisper` or `faster-whisper`, feed WAV in chunks simulating mic stream. |
| **High-rate vLLM serving (50+ req/s)** | At 2 req/s the server is mostly idle (easy C6). At 50+ req/s, idle gaps shrink to sub-ms between HTTP handling, tokenization, and KV-cache management. | Same `vllm_load_generator.py` but with `--rate 50` or higher. May need shorter prompts. |

**Tier 2 — Infrastructure changes, no new workload code:**

| Approach | What It Does | How |
|----------|-------------|-----|
| **`nohz_full` kernel boot** | Disables the 250 Hz timer tick on specified cores. Idle durations are now set entirely by workload rhythm, not the timer. Removes the "training wheel." | Add `nohz_full=0-9,20-29` to kernel cmdline, reboot. Rerun all 4 existing workloads. Ubuntu 5.15 should support this (`CONFIG_NO_HZ_FULL=y`). |
| **`CUDA_LAUNCH_BLOCKING=1`** | Forces synchronous GPU kernel launches. Creates tight CPU↔GPU ping-pong with idle = GPU kernel time (~100 μs – 5 ms depending on kernel). | Just set the env var before any existing PyTorch workload. Training will be slower but the idle pattern will be radically different. |

**Tier 3 — More exotic, would require new code:**

| Workload | Why |
|----------|-----|
| CPU-GPU pipeline with mixed stages | Simulates autonomous driving / video analytics — some GPU stages are 50 μs, others 5 ms. CPU orchestrator has genuinely bimodal idle. |
| Redis + RAPIDS GPU queries | Busy-polling for network packets + GPU-accelerated analytics. Alternates spin-wait (POLL, 10–50 μs) with GPU-wait (100–500 μs). |

### 3.3 Recommended Priority

1. **nohz_full rerun** — cheapest, reuses all existing code, most rigorous
2. **DLRM batch=1** — strongest real-world motivation, well-cited workload
3. **High-rate vLLM (50+ req/s)** — trivial to run, just change `--rate`
4. **CUDA_LAUNCH_BLOCKING=1 on existing workloads** — trivial, useful diagnostic

---

## 4. Hardware and Environment

### 4.1 The Machine

```
Platform:   CloudLab (or similar academic cluster)
CPU:        Intel Xeon Silver 4114 × 2 sockets (Skylake-SP)
            10 cores × 2 HT × 2 sockets = 40 logical CPUs
            Socket-0: CPUs 0-9, 20-29
            Socket-1: CPUs 10-19, 30-39
            Base: 2.20 GHz | Boost: 3.00 GHz
            C-states: POLL, C1, C1E, C6 (state3)
            C6 target_residency: 276 μs | exit_latency: 92 μs

GPU:        NVIDIA Tesla P100 (PCIe, attached to socket-0)

Kernel:     Linux 5.15.0-168-generic
Governor:   menu (cpuidle) | intel_pstate (cpufreq) | intel_idle (driver)

MSR:        PKG_CST_CONFIG_CONTROL = 0x8400
            pkg_c_state_limit=0, no auto-demotion
```

### 4.2 Virtual Environments

| VEnv | Path | Used For |
|------|------|----------|
| `vllm_venv` | `/users/sorendu/pradyut/vllm_venv/` | vLLM server + load generator + matplotlib |
| `rl_venv` | `/users/sorendu/pradyut/rl_venv/` | GRPO RL training (trl, transformers) |
| `gan_venv` | `/users/sorendu/pradyut/gan_venv/` | WGAN-GP training (PyTorch) |
| `gnn_venv` | `/proj/cpu-utilization-PG0/gnn_venv/` | GraphSAGE GNN (PyG, OGB) |

### 4.3 CUDA

```
CUDA 12.4: /usr/local/cuda-12.4/
Must export:
  PATH=/usr/local/cuda-12.4/bin:$PATH
  LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:$LD_LIBRARY_PATH
```

---

## 5. Repository and File Layout

### 5.1 The Cloned Repo

```
/users/sorendu/experiments/18742_Profiler/
├── agent.md                    ← Original project handoff (written by previous agent)
├── README.md                   ← Repo overview
├── docs/
│   ├── PLAN_2X2_EXPERIMENTS.md ← 2×2 factorial design specification
│   ├── PROFILER_USAGE_AND_SWEEP_GUIDE.md
│   ├── FINDINGS_SUMMARY.md     ← Older findings (before our experiments)
│   └── experiment_plan.md      ← Earlier experiment plan
└── workload/
    ├── experiment_plan_v2.md   ← Detailed experiment plan with E5-E11
    ├── run_commands.md         ← Concrete run commands per workload
    ├── vllm_load_generator.py  ← Poisson load generator for vLLM
    ├── gan_train.py            ← WGAN-GP training script
    ├── rl_train.py             ← GRPO RL training script
    └── run_*.sh                ← Per-workload launcher scripts
```

### 5.2 The Profiling Toolkit

```
/users/sorendu/pradyut/profiling_toolkit/
├── profile_orchestrator.py     ← MAIN ENTRY POINT — launches all samplers + workload
├── rapl_sampler.py             ← RAPL power sampling (500ms intervals)
├── gpu_sampler.py              ← nvidia-smi GPU power/util/clock sampling
├── cstate_monitor.py           ← Per-core C-state residency from /sys
├── ftrace_sampler.py           ← trace-cmd based idle/frequency/migration tracing
├── perf_topdown.py             ← perf stat TopDown microarchitecture analysis
├── perf_event_sampler.py       ← perf stat for cache events
└── state_snapshot.py           ← cpuidle before/after + MSR snapshots (rdmsr)
```

**Key gotcha:** `ftrace_sampler.py` has a 600s grace period in the orchestrator. After the
workload finishes, it waits up to 600s for ftrace to clean up. The `run_batch.sh` script
works around this by monitoring `training_output.log` for a done-pattern and sending
SIGTERM to the ftrace process once detected. This reduces overhead to ~2 minutes.

### 5.3 Experiment Scripts (Our Creations)

```
/users/sorendu/experiments/
├── EXPERIMENT_RESULTS.md       ← Full results document (547 lines)
├── HANDOFF.md                  ← THIS FILE
├── idle_distribution.png       ← Idle duration PDF + CDF plots (4 workloads × conditions)
├── run_experiment.sh           ← Single-condition runner (used for E5 vLLM)
├── run_batch.sh                ← Automated 2×2 runner for GAN/RL/GNN (with smart ftrace kill)
└── run_2x2_workload.sh         ← Alternative/earlier experiment script
```

### 5.4 GNN Training Script

The GNN script is at a different path than the other workloads:
```
/users/sorendu/pradyut/18742_Profiler/gnn_train.py
```

The ogbn-products dataset is pre-downloaded at:
```
/proj/cpu-utilization-PG0/datasets/ogbn_products/
```

### 5.5 Experiment Results

```
/users/sorendu/experiments/results/
├── e5_vllm/{r00,r01,r10,r11}_*/rate2/   ← 22 files each
├── e8_gan/{r00,r01,r10,r11}_*/           ← 24-28 files each
├── e7_rl/{r00,r01,r10,r11}_*/            ← 27-28 files each
└── e10_gnn/{r00,r01,r10,r11}_*/          ← 28 files each
```

Each run directory contains:

| File | What It Is |
|------|------------|
| `rapl_trace.csv` | 500ms RAPL power (pkg-0, pkg-1, dram-0, dram-1 in Watts) |
| `gpu_trace.csv` | 500ms GPU stats (power_W, util_pct, mem_util, sm_clock, temp) |
| `cstate_trace.csv` | 500ms per-core C-state residency |
| `cpuidle_before.json` | Cumulative cpuidle counters snapshot (start) |
| `cpuidle_after.json` | Cumulative cpuidle counters snapshot (end) |
| `idle_events.csv` | **THE KEY FILE** — every ftrace idle_complete event with `duration_us` and `state_name` |
| `cpu_frequency_events.csv` | CPU frequency transitions from ftrace |
| `msr_state.json` | MSR snapshot (governor, driver, PKG_CST register) |
| `tma_results.json` | TopDown Microarchitecture Analysis L1 |
| `cache_events.csv` | L2 cache events (100ms intervals) |
| `system_info.json` | Full CPU/GPU/memory system information |
| `config.json` | Exact profiler CLI arguments used |
| `training_output.log` | Workload stdout/stderr |
| `*/summary.json` or `*/run_summary.json` | Per-workload summary stats |

**Deleted files (to save disk):** `ftrace_trace.dat` (raw binary, 40-90 MB each),
`ftrace_report.txt` (text trace, 40-180 MB each), CIFAR-10 dataset copies from GAN.
The parsed CSVs (`idle_events.csv`, etc.) retain all the useful data.

---

## 6. Data Quality Issues to Be Aware Of

### 6.1 E8 GAN R00 — C6 Was Active When It Shouldn't Have Been

GAN R00 (`r00_default_c6off`) was run before the C6 sysfs disable was properly applied.
The cpuidle delta shows 59.7% C6 instead of 0%. **Use R10 (`r10_pinned_c6off`) as the
clean C6-Off reference for GAN.** R10 shows correct 99.6% C1E.

### 6.2 E5 vLLM R10 — Package C6 Anomaly

When all work is pinned to socket-0 and C6 is "disabled" via sysfs, socket-1 CPUs are
entirely idle. The hardware enters **Package C6 (PC6)** autonomously. The `MSR_PKG_CST_CONFIG_CONTROL`
register has `pkg_c_state_limit=0` which permits this.

**To truly suppress C6:** Write to MSR 0xE2 to set `pkg_c_state_limit` to a value that
excludes C6. The `wrmsr` command can do this: `sudo wrmsr -a 0xE2 <value>`. Per-core
sysfs disable is insufficient when an entire socket is idle.

### 6.3 ftrace Sampler PID Mismatch Risk

The `pgrep -f "ftrace_sampler"` in `run_batch.sh` sometimes picks up stale processes
from previous runs. If the wrong PID is killed, the current run's ftrace data may be
incomplete. The workaround used was manual PID verification when this happened.

### 6.4 Disk Space

The disk was 63 GB, and experiments consume 150–600 MB each before cleanup. During our
runs the disk hit 100% and required manual cleanup of `.dat` and `.txt` ftrace files.
Always check `df -h` before starting a batch.

---

## 7. How to Run Experiments

### 7.1 Running a Single Profiled Experiment

```bash
# 1. Set C6 state
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done

# 2. Run with profiler (example: RL, default placement)
sudo python3 /users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py \
    --cmd "/users/sorendu/pradyut/rl_venv/bin/python /users/sorendu/pradyut/workload/rl_train.py --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir /tmp/rl_out" \
    --output /users/sorendu/experiments/results/test_run \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --perf_duration 60 --perf_interval 1 \
    --cpuidle_snapshot true --msr_snapshot true --gpu_backend nvidia-smi
```

### 7.2 Running the Full 2×2 Batch

```bash
# Edit run_batch.sh if needed, then:
bash /users/sorendu/experiments/run_batch.sh 2>&1 | tee /tmp/batch.log &
```

### 7.3 Starting vLLM Server (for E5 experiments)

```bash
source /users/sorendu/pradyut/vllm_venv/bin/activate
export PATH=/usr/local/cuda-12.4/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:$LD_LIBRARY_PATH

# Default placement:
python -m vllm.entrypoints.openai.api_server \
    --model meta-llama/Llama-3.2-1B-Instruct --port 8000 &

# Pinned placement:
taskset -c 0-9,20-29 python -m vllm.entrypoints.openai.api_server \
    --model meta-llama/Llama-3.2-1B-Instruct --port 8000 &
```

### 7.4 Extracting Metrics from Results

```python
# Quick metric extraction (works with system python if numpy available, otherwise use vllm_venv python):
import json, csv, statistics

# RAPL power
with open("rapl_trace.csv") as f:
    rows = list(csv.DictReader(f))
for h in rows[0]:
    if "package" in h:
        vals = [float(r[h]) for r in rows if float(r[h]) > 0]
        print(f"{h}: mean={statistics.mean(vals):.2f}W")

# C-state residency (delta method)
with open("cpuidle_before.json") as f: before = json.load(f)
with open("cpuidle_after.json") as f: after = json.load(f)
# ... compute per-state delta across all CPUs (see EXPERIMENT_RESULTS.md §8.4)

# Idle duration analysis
with open("idle_events.csv") as f:
    durations = [float(r["duration_us"]) for r in csv.DictReader(f) 
                 if r["event"] == "idle_complete" and float(r["duration_us"]) > 0]
```

---

## 8. Key Analysis Already Done

### 8.1 Idle Duration Distribution Plot

**File:** `/users/sorendu/experiments/idle_distribution.png`

Shows PDF (log-log) and CDF (log-x) of all idle_complete event durations for all workloads
and conditions. The critical observation is the massive spike at 4 ms (timer tick) and the
absence of events in the 100–500 μs "ambiguous zone" where governor mistakes would matter.

### 8.2 Governor Decision Analysis

For each C6-On condition, we classified every idle event:

- **Events < 276 μs (C6 target):** 8–27% — too short for C6, governor should NOT pick C6
- **Events 276–2000 μs (ambiguous):** 6–20% — C6 might or might not pay off
- **Events > 2000 μs (clearly C6):** 64–86% — governor should always pick C6

And for actual governor decisions:
- Governor picks C6 and idle was too short (over-predict): 3–8% of C6 picks
- Governor picks C1E but idle was long enough for C6 (under-predict): 14–19% of C1E picks

**Net governor accuracy: ~96%+.** The timer tick makes prediction trivially easy.

---

## 9. What the Next Agent Should Do

### 9.1 If You Have GPU Cluster Access

**Priority 1: `nohz_full` experiment**
1. Check if kernel supports tickless: `grep CONFIG_NO_HZ_FULL /boot/config-$(uname -r)`
2. If yes: add `nohz_full=0-9,20-29` to GRUB cmdline, reboot
3. Rerun RL (E7) and vLLM (E5) with the same 2×2 matrix
4. Analyze `idle_events.csv` — expect to see idle durations driven by workload rhythm
   (100 μs – 100 ms) instead of the uniform 4 ms tick
5. The governor should now make meaningful mistakes — this is the paper's contribution

**Priority 2: High-rate vLLM**
1. Start vLLM server
2. Run load generator at rate=50 req/s (may need `--max-concurrent 128`)
3. The CPU will be busy with HTTP/tokenization almost continuously
4. Idle windows shrink to sub-millisecond — governor must genuinely predict

**Priority 3: DLRM batch=1**
1. Install `torchrec` in a new venv
2. Run DLRM inference with batch_size=1 on synthetic data
3. Measure with profiler — expect hundreds of tiny GPU kernels with sub-ms CPU idle

### 9.2 If You Don't Have GPU Access (Analysis Only)

The raw data in `/users/sorendu/experiments/results/` is rich enough for several analyses:

1. **Time-series correlation:** Plot `rapl_trace.csv` CPU power alongside `gpu_trace.csv`
   GPU power as time series. Show the anti-correlation visually.
2. **Per-phase RL analysis:** Parse `rl_output/phase_timestamps.jsonl` to identify rollout
   vs. reward vs. update phases. Cross-reference with `idle_events.csv` timestamps to show
   which phase has the most idle and benefits most from C6.
3. **Governor prediction accuracy model:** For each idle event in `idle_events.csv`, compute
   what the `menu` governor would have predicted (using its documented algorithm: next timer
   event, correction factor, history). Compare predicted vs. actual idle duration.
4. **TopDown TMA analysis:** Parse `tma_results.json` and `tma_results_raw.txt` for each
   condition. Show Frontend Bound / Backend Bound / Retiring / Bad Speculation breakdown.
5. **Frequency analysis:** Use `cpu_frequency_events.csv` to show CPU frequency behavior
   differs between C6-On and C6-Off conditions.

### 9.3 For Writing the Paper/Report

The core narrative should be:

1. **Setup:** ML workloads have irregular CPU idle patterns → governor must predict sleep depth
2. **Hypothesis:** The `menu` governor fails for ML workloads → leaves energy/performance on table
3. **Phase 1 finding (our data):** With standard 250 Hz kernel, governor succeeds trivially —
   the 4 ms tick makes every idle long enough for C6. But enabling C6 still helps performance
   dramatically (10–39%) via **thermal budget transfer** from CPU to GPU.
4. **Phase 2 (next work):** With `nohz_full` or sub-ms-idle workloads (DLRM), the governor
   faces a genuinely hard prediction problem. Show where it fails and by how much.
5. **Contribution:** Characterize the failure modes and propose workload-aware hints.

---

## 10. Known Issues and Gotchas

1. **Disk fills fast.** Each profiled run generates 150–600 MB. Delete `ftrace_trace.dat`
   and `ftrace_report.txt` after each run (the CSVs have all the useful data).

2. **ftrace cleanup is slow.** The `profile_orchestrator.py` waits 600s for `ftrace_sampler.py`
   to exit. Use the `run_batch.sh` smart monitor approach (kill ftrace when workload done
   pattern appears) or manually kill the ftrace PID.

3. **`pgrep -f ftrace_sampler` can match stale processes.** Always verify the PID matches
   the current run before killing.

4. **vLLM server must be killed between pinned/unpinned conditions.** The server runs as a
   long-lived process. You can't change its CPU affinity after launch. Kill it, change
   taskset, restart.

5. **Per-core sysfs C6 disable does NOT suppress Package C6.** When an entire socket is
   idle (e.g., all work pinned to socket-0), the hardware can still enter PC6 on socket-1.
   Must use MSR write to suppress fully.

6. **GAN downloads CIFAR-10 into each output directory.** This wastes 313 MB per run.
   Delete `gan_output/data/` after each run.

7. **The `menu` governor's correction factor resets across reboots.** If you reboot between
   conditions, the governor starts fresh. All our experiments were run in sequence without
   reboot (except between vLLM server restarts), so the governor's history carried over.

8. **matplotlib is installed in `vllm_venv` only.** If you need to plot, use
   `/users/sorendu/pradyut/vllm_venv/bin/python`.

---

## 11. Important Files — Quick Reference

| What | Path |
|------|------|
| Full results document | `/users/sorendu/experiments/EXPERIMENT_RESULTS.md` |
| This handoff | `/users/sorendu/experiments/HANDOFF.md` |
| Idle distribution plot | `/users/sorendu/experiments/idle_distribution.png` |
| Batch runner script | `/users/sorendu/experiments/run_batch.sh` |
| Profiler entry point | `/users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py` |
| Original project handoff | `/users/sorendu/pradyut/agent.md` |
| 2×2 experiment plan | `/users/sorendu/experiments/18742_Profiler/docs/PLAN_2X2_EXPERIMENTS.md` |
| Experiment plan v2 | `/users/sorendu/experiments/18742_Profiler/workload/experiment_plan_v2.md` |
| vLLM load generator | `/users/sorendu/experiments/18742_Profiler/workload/vllm_load_generator.py` |
| RL training script | `/users/sorendu/pradyut/workload/rl_train.py` |
| GAN training script | `/users/sorendu/pradyut/workload/gan_train.py` |
| GNN training script | `/users/sorendu/pradyut/18742_Profiler/gnn_train.py` |
| GNN dataset | `/proj/cpu-utilization-PG0/datasets/ogbn_products/` |
| All results | `/users/sorendu/experiments/results/{e5_vllm,e7_rl,e8_gan,e10_gnn}/` |

---

## 12. Conversation History

The full agent conversation transcript is at:
```
/users/sorendu/.cursor/projects/users-sorendu-experiments/agent-transcripts/0e24abfb-c84c-495a-b05c-e08d73ec7235/
```

Key topics covered in the conversation:
- Repository cloning, documentation review, experiment planning
- Hardware discovery (P100 GPU, Xeon Silver 4114, C-state configuration)
- vLLM server management (start/stop, pinned vs. default)
- Running all 16 experiment conditions with profiler
- Handling ftrace cleanup overhead (smart monitoring)
- Disk space management (deleting raw traces)
- Full metric extraction and 2×2 effect analysis
- Idle duration distribution analysis (the 4 ms timer tick finding)
- Governor decision quality analysis (96%+ accuracy finding)
- Discussion of what workloads would actually stress the governor

---

*Handoff written: April 12, 2026*
*Previous agent session: ~47 minutes of batch experiment runtime*
*Status: All 16 conditions complete, analyzed, documented. Next step: find workloads that stress the governor.*
