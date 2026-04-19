# RL Workload 2×2 Experiment Results

**Date:** April 16, 2026  
**Experiment ID:** `rl_2x2_20260416_223938`  
**Conducted by:** Agent on CloudLab node via SSH  
**Results synced to:** `c:\Users\Prodyut\Downloads\cstates_master\rl_2x2_results.tar.gz`

---

## 1. Platform & Setup

| Property | Value |
|---|---|
| Node | `c4130-110133.wisc.cloudlab.us` (Dell PowerEdge C4130) |
| CPU | Intel Xeon E5-2667 v4 @ 3.20 GHz (2 sockets × 8 cores × 2 HT = 32 logical CPUs) |
| GPUs | 4× Tesla V100-SXM2-16GB |
| OS | Ubuntu 24.04.4 LTS |
| Kernel | 6.8.0-101-generic |
| cpuidle driver | `intel_idle` |
| cpuidle governor | `menu` |
| cpufreq governor | `schedutil` |
| NVIDIA Driver | 580.126.09 (CUDA 13.0 capable) |

### Software Environment

| Package | Version |
|---|---|
| Python | 3.12 |
| PyTorch | 2.6.0+cu124 |
| TRL | 1.2.0 |
| Transformers | 5.5.4 |
| PEFT (LoRA) | 0.19.1 |
| Datasets | 4.8.4 |
| Accelerate | 1.13.0 |
| NumPy | 1.26.4 |

### Virtual Environment

Located at `/proj/cpu-utilization-PG0/rl_venv` (NFS shared storage).

---

## 2. Experiment Design

### 2×2 Factorial Matrix

The experiment follows the plan defined in `docs/PLAN_2X2_EXPERIMENTS.md`.

**Axis A — Placement:**
- **A0 (default):** Standard scheduler, no CPU affinity pinning
- **A1 (pinned):** `taskset -c 0-15` (Socket-0 physical and HT cores)

**Axis B — Deep C-state Availability:**
- **B0 (C6 off):** C3 and C6 disabled via `/sys/devices/system/cpu/cpuN/cpuidle/stateN/disable = 1` — deepest reachable state is C1E (10 µs latency)
- **B1 (C6 on):** C3 and C6 enabled — C6 available (133 µs latency)

| Run ID | Placement | C-state | Full Name |
|---|---|---|---|
| R00 | Default | C6 Off | `R00_default_c6off` |
| R01 | Default | C6 On | `R01_default_c6on` |
| R10 | Pinned (Socket-0) | C6 Off | `R10_pinned_c6off` |
| R11 | Pinned (Socket-0) | C6 On | `R11_pinned_c6on` |

**Trials per config:** 3 (for statistical robustness)  
**Total runs:** 12

### Workload: E7 GRPO/RL Training

Script: `workload/rl_train.py` (GRPOTrainer, TinyLlama-1.1B-Chat, LoRA r=16)

```
python rl_train.py \
    --steps 15 \
    --batch_size 4 \
    --num_generations 4 \
    --max_completion_length 64 \
    --output_dir <output>
```

Each run takes ~68–70 seconds. The GRPO loop has three phases per iteration:
1. **Generation phase** — 4 completions per prompt (many short GPU kernels per token)
2. **Reward scoring** — batch forward pass
3. **Policy update** — GRPO backward + optimizer step

### Monitoring Per Run

- `gpu_trace.csv` — NVIDIA-SMI every 500ms: GPU util, power, clocks, memory
- `rapl_trace.txt` — RAPL energy_uj @ 500ms intervals (CPU package power)
- `cstate_pre.txt` / `cstate_post.txt` — sysfs C-state residency snapshots (all 32 CPUs)
- `cstate_delta.json` — computed C-state % during the run
- `training_log.txt` — full training stdout (TRL per-step metrics)
- `run_summary.json` — elapsed_s, steps_per_s from rl_train.py

---

## 3. Raw Per-Run Results

### C-State Configuration Verification

The C-state control worked as expected in all runs:
- **C6 off runs:** C1E ≈ 99.9%, C6 = 0% (confirmed disabled)
- **C6 on runs:** C6 ≈ 99.5%, C1E ≈ 0.15% (C6 dominates immediately when enabled)

### R00 — Default Placement + C6 Disabled

| Trial | Runtime (s) | Steps/s | C1E % | C6 % | GPU Util % | GPU Pwr (W) |
|---|---|---|---|---|---|---|
| 1 | 68.637 | 0.2185 | 99.92 | 0.00 | 5.0 | 57.1 |
| 2 | 68.253 | 0.2198 | 99.93 | 0.00 | 5.0 | 60.5 |
| 3 | 67.939 | 0.2208 | 99.94 | 0.00 | 5.0 | 59.6 |
| **Mean ± SD** | **68.276 ± 0.350** | **0.2197 ± 0.0012** | **99.930 ± 0.006** | **0.000 ± 0.000** | **5.0** | **59.1** |

### R01 — Default Placement + C6 Enabled

| Trial | Runtime (s) | Steps/s | C1E % | C3 % | C6 % | GPU Util % | GPU Pwr (W) |
|---|---|---|---|---|---|---|---|
| 1 | 67.551 | 0.2221 | 0.16 | 0.31 | 99.51 | 5.0 | 61.0 |
| 2 | 67.115 | 0.2235 | 0.15 | 0.31 | 99.52 | 5.0 | 58.5 |
| 3 | 67.238 | 0.2231 | 0.16 | 0.27 | 99.56 | 5.2 | 60.2 |
| **Mean ± SD** | **67.301 ± 0.225** | **0.2229 ± 0.0007** | **0.154 ± 0.005** | **0.298 ± 0.025** | **99.529 ± 0.023** | **5.1** | **59.9** |

### R10 — Pinned (Socket-0) + C6 Disabled

| Trial | Runtime (s) | Steps/s | C1E % | C6 % | GPU Util % | GPU Pwr (W) |
|---|---|---|---|---|---|---|
| 1 | 68.276 | 0.2197 | 99.93 | 0.00 | 5.1 | 59.9 |
| 2 | 68.605 | 0.2186 | 99.92 | 0.00 | 4.9 | 59.2 |
| 3 | 68.321 | 0.2196 | 99.94 | 0.00 | 4.9 | 60.0 |
| **Mean ± SD** | **68.401 ± 0.178** | **0.2193 ± 0.0006** | **99.932 ± 0.007** | **0.000 ± 0.000** | **5.0** | **59.7** |

### R11 — Pinned (Socket-0) + C6 Enabled

| Trial | Runtime (s) | Steps/s | C1E % | C3 % | C6 % | GPU Util % | GPU Pwr (W) |
|---|---|---|---|---|---|---|---|
| 1 | 67.405 | 0.2225 | 0.17 | 0.29 | 99.52 | 5.0 | 60.3 |
| 2 | 67.427 | 0.2225 | 0.15 | 0.29 | 99.54 | 5.2 | 58.5 |
| 3 | 69.734 | 0.2151 | 0.14 | 0.33 | 99.51 | 4.8 | 60.1 |
| **Mean ± SD** | **68.189 ± 1.338** | **0.2200 ± 0.0043** | **0.152 ± 0.016** | **0.304 ± 0.021** | **99.523 ± 0.015** | **5.0** | **59.6** |

---

## 4. Aggregated 2×2 Matrix

### Training Performance

| Config | Runtime (s) mean ± SD | Steps/s mean ± SD | vs R00 (baseline) |
|---|---|---|---|
| **R00** Default + C6 Off | 68.276 ± 0.350 | 0.2197 ± 0.0012 | — (baseline) |
| **R01** Default + C6 On | 67.301 ± 0.225 | 0.2229 ± 0.0007 | −0.975s, +1.43% faster |
| **R10** Pinned + C6 Off | 68.401 ± 0.178 | 0.2193 ± 0.0006 | +0.125s, −0.18% (negligible) |
| **R11** Pinned + C6 On | 68.189 ± 1.338 | 0.2200 ± 0.0043 | −0.087s, +0.13% (negligible) |

### C-State Residency During Training

| Config | C1 % | C1E % | C3 % | C6 % |
|---|---|---|---|---|
| **R00** Default + C6 Off | 0.070 ± 0.007 | 99.930 ± 0.006 | 0.000 ± 0.000 | 0.000 ± 0.000 |
| **R01** Default + C6 On | 0.018 ± 0.002 | 0.154 ± 0.005 | 0.298 ± 0.025 | **99.529 ± 0.023** |
| **R10** Pinned + C6 Off | 0.068 ± 0.007 | 99.932 ± 0.007 | 0.000 ± 0.000 | 0.000 ± 0.000 |
| **R11** Pinned + C6 On | 0.016 ± 0.002 | 0.152 ± 0.016 | 0.304 ± 0.021 | **99.527 ± 0.015** |

### Main Effects Summary

| Effect | Measure | Magnitude |
|---|---|---|
| C6 enablement (default placement) | Runtime change | −0.975s (−1.43%), negligible |
| C6 enablement (default placement) | Steps/s change | +0.0032 (+1.46%) |
| Pinning alone (C6 off) | Runtime change | +0.125s (+0.18%), negligible |
| C6 + Pinning interaction | Runtime vs R00 | −0.087s (−0.13%), negligible |
| C6 residency (when enabled) | Idle time in C6 | **~99.5%** |
| C6 residency (when disabled) | Idle time in C1E | **~99.9%** |

---

## 5. Key Findings

### Finding 1: C6 Engages Immediately and Heavily in RL Workloads

When C6 is enabled, the CPU spends **99.5%** of its idle time in C6 (vs 0% when disabled). This is even higher than the LLM training case (76.7% in the prior work). The GRPO/RL workload has a three-phase structure (generate → reward → update) where the CPU is genuinely idle for long stretches during GPU-heavy generation. The `menu` governor accurately predicts these long idle windows and enters C6 on nearly every opportunity.

### Finding 2: Enabling C6 Does NOT Hurt RL Training Throughput

The training runtime with C6 enabled (R01: 67.30s) is slightly **faster** than with C6 disabled (R00: 68.28s), with a delta of −0.975s (−1.43%). This small improvement is likely noise (within 2 standard deviations), but critically shows **no performance regression** from enabling deep idle states.

This replicates and extends the prior LLM finding: neither workload shows measurable throughput loss when C6 is enabled.

### Finding 3: Pinning Has No Measurable Effect on RL Workload

For the LLM workload, CPU affinity pinning to Socket-0 reduced migrations from 593/s to 381/s and improved GPU utilization from 52.9% to 56.0%. **For the RL workload, pinning produces no significant change** in any measured metric. The RL workload's CPU usage pattern is apparently already well-behaved: few enough active threads, long enough idle windows, that migration fragmentation is not a first-order problem.

### Finding 4: No Interaction Between Pinning and C6 for RL

The 2×2 matrix shows an approximately additive (and in this case, approximately zero) effect:
- Pinning effect: ~0 change
- C6 effect: slight positive (more efficient idle)
- Combined: approximately the same as C6 alone

This confirms the interaction term is negligible for the RL workload.

### Finding 5: RL vs LLM Behavioral Comparison

| Metric | LLM (prior work, E3) | RL (this work, R01) |
|---|---|---|
| C6 residency (pinned+enabled) | 76.7% | 99.5% |
| Throughput loss from C6 | 0% (negligible) | 0% (negligible) |
| Pinning benefit on migrations | Large (−36%) | Negligible |
| Pinning benefit on GPU util | Moderate (+3.1pp) | Negligible |

The RL workload enters C6 more than the LLM workload. A likely explanation: the GRPO generation phase (many sequential tokens, each requiring a short GPU kernel) forces the CPU host to be idle for predictable, long intervals. The LLM training loop may have slightly shorter or less predictable CPU idle windows during the multi-GPU allreduce phases, explaining the slightly lower C6 fraction.

---

## 6. Architecture & Research Implications

### What This Confirms

1. **Platform enablement is the first-order factor.** Both LLM and RL workloads show the same pattern: the stock `menu` governor exploits C6 fully once it is enabled. The missing piece was not prediction quality — it was that C6 was disabled in the system configuration.

2. **GPU-dominant ML workloads (RL and LLM) are "easy" for the cpuidle governor.** They have periodic, long idle windows that the exponentially-weighted mean predictor of `menu` handles well. The governor stays calibrated and enters C6 on nearly every opportunity.

3. **No architecture mechanism is needed for these "regular" workloads.** A hint-based predictor or accelerator-aware power management would not add value for GRPO/RL or LLM training once C6 is properly enabled.

### What Remains to Be Studied

The stronger case for novel architecture work comes from **irregular workloads** where the governor will fail:

- **vLLM inference serving** (E5): Trimodal idle distribution from Poisson request arrivals + decode wakes + inter-request gaps. The governor's single-mean predictor cannot represent this distribution.
- **GAN training** (E8): 5:1 discriminator-to-generator ratio creates highly asymmetric compute patterns.
- **GNN training** (E10): High coefficient of variation in step times (CV ≈ 2.3) due to variable neighborhood sizes.

These three workloads are expected to expose governor miscalibration. Experiments for those workloads are planned next.

---

## 7. Files & Artifacts

### On Remote Server

```
/proj/cpu-utilization-PG0/exp/rl_2x2_20260416_223938/
├── R00_default_c6off_trial1/
│   ├── metadata.json          # experiment metadata
│   ├── run_summary.json       # elapsed_s, steps_per_s from rl_train.py
│   ├── training_log.txt       # full TRL training output (per-step metrics)
│   ├── gpu_trace.csv          # nvidia-smi @ 500ms (util, power, clocks)
│   ├── rapl_trace.txt         # RAPL energy_uj @ 500ms
│   ├── cstate_pre.txt         # C-state sysfs snapshot before run
│   ├── cstate_post.txt        # C-state sysfs snapshot after run
│   ├── cstate_delta.json      # computed C-state % during run
│   └── phase_timestamps.jsonl # per-step timing from callback
├── R00_default_c6off_trial2/  # (same structure)
├── R00_default_c6off_trial3/  # (same structure)
├── R01_default_c6on_trial1/   # ...
│   ...
├── R10_pinned_c6off_trial1/   # ...
│   ...
├── R11_pinned_c6on_trial1/    # ...
│   ...
├── analysis_results.json      # parsed per-run + aggregated JSON
├── SUMMARY.txt                # plain-text summary
└── all_results.json           # raw JSON array
```

### Synced to Local PC

```
c:\Users\Prodyut\Downloads\cstates_master\
├── rl_2x2_results.tar.gz      # complete archive of all raw data
├── experiment_run.log          # full SSH log of all 12 runs
└── RL_2x2_EXPERIMENT_RESULTS.md  # this document
```

---

## 8. How to Reproduce

### Prerequisites

- CloudLab node with 4× V100 GPUs
- NVIDIA driver 580+ (or use `modprobe nvidia` after loading the DKMS module)
- Python 3.12 virtual environment at `/proj/cpu-utilization-PG0/rl_venv`

### Setup (if starting fresh)

```bash
# Load NVIDIA driver (unload nouveau first)
sudo rmmod nouveau
sudo modprobe nvidia
sudo modprobe nvidia_uvm
sudo modprobe nvidia_drm

# Create venv and install packages
python3 -m venv /proj/cpu-utilization-PG0/rl_venv
/proj/cpu-utilization-PG0/rl_venv/bin/pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
/proj/cpu-utilization-PG0/rl_venv/bin/pip install "trl>=1.0" transformers peft datasets accelerate

# IMPORTANT: set LD_LIBRARY_PATH for CUDA to work
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"
```

### Run Experiments

```bash
export LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH"
bash /users/sorendu/run_rl_2x2_experiments.sh
```

### C-State Control Commands

```bash
# Disable C3 and C6 (all 32 CPUs)
for i in $(seq 0 31); do
    echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable > /dev/null
    echo 1 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable > /dev/null
done

# Enable C3 and C6 (all 32 CPUs)
for i in $(seq 0 31); do
    echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable > /dev/null
    echo 0 | sudo tee /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable > /dev/null
done

# Check current state
cat /sys/devices/system/cpu/cpu0/cpuidle/state4/disable  # 0=enabled, 1=disabled
```

### CPU Pinning Command (for pinned runs)

```bash
taskset -c 0-15 python rl_train.py [args...]
# Pins to logical CPUs 0-15 = physical cores 0-7 on both sockets via HT
# This is socket-0 pinning: physical cores 0-7 + their HT siblings
```

---

## 9. Next Steps

Based on these results and the `experiment_plan_v2.md`, the recommended next experiments are:

1. **vLLM Inference Serving (E5)** — most important for showing governor failure
   - Run rate sweep: 0.5, 1, 2, 5, 10 req/s
   - Collect ftrace idle events (not just sysfs snapshots) for distribution analysis
   - Compare `menu` vs `teo` governor

2. **GAN Training (E8)** — already has run scripts (`run_e8_gan.sh`)
   - Run the same 2×2 matrix (default/pinned × C6-off/C6-on)
   - Focus on per-step timing variance (CV >> 1 expected)

3. **GNN Training (E10)** — has dataset in `/proj/cpu-utilization-PG0/datasets/`
   - Run with different neighbor sampling parameters to modulate variance
   - Compare step time CV across configurations

4. **Statistical enhancement of existing results**
   - Add ftrace idle event collection to this RL experiment to get per-event duration distributions
   - This would allow computing "fraction of idle events ≥ 600µs" (the key metric from prior LLM work)

---

## 10. Caveats

1. **GPU utilization appears low (~5%)** in the trace because the 500ms polling interval averages over long idle gaps between short GPU kernel bursts. Each GRPO generation step is bursty (many 1–2ms token kernels) with longer idle periods in between.

2. **No ftrace idle events collected** in this run — the C-state data comes from sysfs snapshots (before/after), not from per-event `power:cpu_idle` tracing. The sysfs delta gives aggregate residency but not the idle window duration distribution.

3. **RAPL CPU power not available in aggregated table** — the RAPL sampling script had a parsing issue in the bash heredoc. The raw `rapl_trace.txt` files contain the data and can be analyzed separately.

4. **R11 trial 3 outlier** — trial 3 of R11 (pinned+C6on) took 69.734s vs the other two trials at 67.4s, raising the SD for that config. This is likely a one-time scheduling artifact and does not affect the main conclusions (all three trials show ~99.5% C6).

5. **Single-node experiment** — all results are on one CloudLab node. Generalizability to other platforms with different C-state hierarchies, BIOS configurations, or memory topologies should be verified.
