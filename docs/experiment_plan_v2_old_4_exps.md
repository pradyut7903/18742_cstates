# Experiment Analysis, Gap Identification, and Next-Step Planning

**Date:** 2026-04-11
**Platform:** CloudLab 2-socket Intel Xeon E5-2667 v4 (Broadwell), 32 logical cores, 4x Tesla V100-SXM2-16GB
**Kernel:** 5.15.0-168-generic | **cpuidle governor:** menu | **cpufreq governor:** schedutil | **cpuidle driver:** intel_idle

---

## 1. Inventory of Completed Experiments

| ID | Folder | GPUs | Pinning | C3/C6 | Save Ckpt | Script |
|----|--------|------|---------|-------|-----------|--------|
| R1 | `train_llm_v100_run1_cuda118/` | 1 | None (default) | Disabled | Yes | `llm_train.py` |
| E1 | `train_llm_v100_exp06/` | 4 | None (unpinned) | Disabled | Yes | `llm_train.py` |
| E2 | `train_llm_v100_exp06_socket0_pinned_nosave/` | 4 | Socket 0 | Disabled | No | `llm_train_nosave.py` |
| E3 | `train_llm_v100_exp06_socket0_pinned_nosave_c6on/` | 4 | Socket 0 | **Enabled** | No | `llm_train_nosave.py` |

All four runs train TinyLlama-1.1B-Chat for 100 steps with DeepSpeed on the same node. The workload is a standard supervised fine-tuning loop with fixed batch size and fixed sequence length.

### Configuration knobs varied

1. **Core pinning** -- taskset to socket-0 cores vs. letting the scheduler place freely.
2. **Deep C-states (C3/C6)** -- toggled via `/sys/devices/system/cpu/cpuN/cpuidle/stateN/disable`. When disabled, the deepest reachable state is C1E (latency = 10 us). When enabled, C6 is available (latency = 133 us).
3. **Checkpoint saving** -- E1 saves a checkpoint at the end; E2/E3 skip it. This makes E2/E3 comparable but E1 vs E2 not perfectly apples-to-apples on runtime.

### MSR state (all runs)

`MSR_PKG_CST_CONFIG_CONTROL = 0x8400`: C1 auto-demotion = False, C3 auto-demotion = False, pkg_c_state_limit = 0. This means the hardware does not automatically demote C-state requests; the governor's decision is taken at face value.

---

## 2. Results Summary

| Metric | R1 (1-GPU) | E1 (unpinned, C6 off) | E2 (pinned, C6 off) | E3 (pinned, C6 on) |
|--------|-----------|----------------------|---------------------|---------------------|
| Train runtime (s) | 299.9 | 302.4 | 281.7 | 281.4 |
| Steps/s | 0.333 | 0.331 | 0.355 | 0.355 |
| Train loss | 1.323 | 1.357 | 1.357 | 1.357 |
| Profiler duration (s) | 371.1 | 359.4 | 317.0 | -- |
| Avg CPU C0 (%) | 16.6 | 28.2 | 22.3 | 22.7 |
| Avg CPU idle (%) | 83.4 | 71.8 | 77.7 | 77.3 |
| Avg CPU C6 (%) | 0.0 | 0.0 | 0.0 | **76.7** |
| Busiest GPU util (%) | 43.5 | 52.9 | 56.0 | 56.2 |
| Highest mean pkg power (W) | 47.32 | 55.94 | 69.54 | 65.86 |
| Idle event count | N/A | 3,200,195 | 2,548,518 | N/A* |
| Mean idle duration (us) | N/A | 2,961.7 | 10,845.6 | N/A* |
| Idle count >= 600 us (%) | N/A | 44.4 | 60.3 | N/A* |
| Idle time >= 600 us (%) | N/A | 97.9 | 99.7 | N/A* |
| Migrations/s | N/A | 593.27 | 380.99 | N/A* |

*E3 had ftrace/idle-event collection issues; its profiling summary says "Idle events: not available."

### Requested-vs-Actual C-state residency (from sysfs deltas)

Both E1 and E2 show **100% of non-POLL idle time in C1E**, with C3=0 and C6=0, confirming deep states were truly disabled. E3's cstate_trace.csv shows non-zero C3 and C6 columns on active cores, confirming deep states were engaged during training.

---

## 3. The Missing Experiment: C6-Enabled + Unpinned

### Was it conducted?

**No.** There is no folder matching `*_c6on` without `pinned` in the name. The experiment matrix has a gap:

| | C6 Disabled | C6 Enabled |
|-----------------|-------------|------------|
| **Unpinned** | E1 | **GAP** |
| **Pinned (S0)** | E2 | E3 |

### Why this gap matters

The current results show that C6 + pinning produces 76.7% C6 residency with no throughput loss. But we cannot distinguish two entangled effects:

1. **Does pinning enable deep idle by consolidating work?** Pinning concentrates threads on one socket, leaving the other socket completely idle. Deep C-state residency might just be the remote socket sleeping, not the active cores intelligently entering C6.

2. **Does C6 alone (without pinning) already help?** If unpinned + C6 also produces high C6 residency, then the pinning contribution is purely about reducing migrations and improving cache locality, not about enabling deep idle per se.

3. **Does the migration rate interact with C6 wake-up latency?** Unpinned has 593 migrations/s vs 381 pinned. With C6's 133 us exit latency, frequent migrations could create a pathological pattern: the governor enters C6, then a migration forces a wake-up before the break-even time, wasting the transition energy.

### Recommendation

**Run E4: 4-GPU, unpinned, C6 enabled, no save.** This completes the 2x2 factorial and answers whether migrations + C6 interact negatively. Use the same `llm_train_nosave.py` and ensure idle event tracing works (the E3 ftrace collection failed; fix the trace-cmd configuration or increase buffer size).

---

## 4. Key Observations from Existing Data

### 4.1 The current workload is "easy" for the menu governor

The LLM training loop is a textbook periodic workload:

```
for step in range(100):
    batch = next(dataloader)        # CPU: ~brief
    loss = model(batch)             # GPU: ~2.8s compute
    loss.backward()                 # GPU: ~similar
    allreduce(gradients)            # GPU/NCCL: ~brief
    optimizer.step()                # GPU: ~brief
```

Each step takes roughly the same time. The CPU is active for a brief burst (data loading, launching kernels, gradient sync coordination), then idle for a long, predictable window while the GPU computes. The data confirms this:

- **97.9%** of idle TIME (unpinned) and **99.7%** (pinned) exceeds the 600 us C6 break-even threshold.
- Mean idle duration is **2.96 ms** (unpinned) and **10.85 ms** (pinned) -- both far above the 133 us C6 exit latency.
- The idle windows are periodic with low variance within a step.

The menu governor uses a corrected exponential average of recent idle durations. For a periodic signal like this, the average converges quickly and stays accurate. The governor will correctly predict "long idle" and enter C6 on nearly every opportunity.

**Implication for the research:** If the contribution is "the governor should enter C6 during GPU training," the menu governor already does this well. The results from E3 prove it: 76.7% C6 with no perf loss. This is not a moat -- it is a confirmation that the existing governor works.

### 4.2 Where the opportunity lies

The research moat must come from workloads where the menu governor **fails** -- where it either:

- **(a) Under-predicts** idle duration (stays in C1E when C6 was safe) → wasted power savings
- **(b) Over-predicts** idle duration (enters C6 when the wake-up comes quickly) → latency penalty from 133 us exit + potential cache cold effects
- **(c) Cannot adapt** to phase transitions or multimodal idle distributions

The menu governor's weakness is well-documented in the kernel community: it uses a single corrected-mean predictor with a "typical interval" heuristic. It struggles with:

1. **High variance** in idle duration (coefficient of variation >> 1)
2. **Bimodal/multimodal** distributions (e.g., mix of 50 us and 5000 us idles)
3. **Non-stationary** patterns (idle distribution changes over time)
4. **Sudden phase transitions** (the average lags behind a regime change)

### 4.3 The idle event distributions hint at structure

From the per-CPU idle_event_summary.csv (E1 baseline, unpinned):

- CPU 0-1 (likely DataLoader workers): mean ~560-590 us, median ~178-343 us, only 40% of events >= 600 us. **These cores have short, irregular idle windows.**
- CPU 2-8 (mixed DeepSpeed workers + system): mean ~1400-4700 us, median ~187-769 us. **Wide spread between mean and median indicates right-skewed distribution -- many short idles, some very long ones.**
- CPU 9-31 (mostly idle): mean ~5000-8200 us, median ~930-3980 us. **Predominantly long idles from system daemons.**

The bimodality on data-loading cores (CPU 0-1) is exactly the pattern that confuses the menu governor. A workload that forces MORE cores into this bimodal regime would expose the governor's weakness.

---

## 5. Proposed Irregular Workloads

The goal is to find workloads where CPU idle windows are **unpredictable** -- high variance, multimodal, or non-stationary -- so the menu governor makes systematically wrong C-state decisions. Each proposal includes a rationale for why the idle pattern is irregular and an estimate of implementation difficulty.

### 5.1 LLM Inference Serving with Variable Request Arrivals

**Priority: HIGHEST -- this is the single most important experiment for the moat.**

**Description:** Run a model server (vLLM or HuggingFace TGI) serving TinyLlama with a synthetic client generating requests at Poisson-distributed inter-arrival times with variable prompt lengths.

**Why idle windows are irregular:**
- Request arrivals are stochastic (Poisson) -- inter-arrival times are exponentially distributed with high variance.
- Each request triggers a prefill phase (one large GPU kernel, duration proportional to prompt length) followed by autoregressive decode (many tiny GPU kernels, one per output token, each ~0.5-2 ms).
- Between requests: the CPU may be idle for milliseconds to seconds.
- During decode: the CPU wakes every few milliseconds to manage the KV cache and schedule the next token's kernel launch. These are very short wakes (~10-100 us) interleaved with short GPU compute (~1-2 ms).
- Continuous batching (if used) adds/removes requests from the batch dynamically, creating irregular batch-size transitions.

**Expected idle pattern:**
- **Trimodal distribution**: (1) ultra-short wakes during decode (~10-100 us, below C6 break-even), (2) medium gaps between decode iterations (~1-2 ms, borderline C6), (3) long inter-request gaps (>10 ms, clearly C6-worthy).
- The menu governor's single-value predictor cannot represent a trimodal distribution. It will average across modes and make wrong decisions for at least two of the three.

**What to measure:**
- Idle window CDF/PDF -- expect trimodal shape vs. unimodal for training.
- Menu governor's requested vs. actual C-state. Look for mismatches: C1E chosen when C6 was safe (mode 3), C6 chosen when wake-up was imminent (mode 1).
- Tail latency (P99 time-to-first-token, P99 inter-token latency) with C6 on vs. off.
- Total package energy (RAPL) with C6 on vs. off -- the power savings that ARE achievable.

**Implementation difficulty: MEDIUM.** Install vLLM (`pip install vllm`), load TinyLlama, write a Python client with `numpy.random.exponential` for inter-arrival times and `numpy.random.choice` for prompt lengths from a distribution. Alternatively, use `text-generation-benchmark` or `locust`. The V100 has 16 GB -- TinyLlama-1.1B fits easily for inference.

**Sweep parameters:**
- Request rate: 0.5, 1, 2, 5, 10 requests/s (light to saturated)
- Prompt length distribution: uniform(32, 512) tokens
- Max output tokens: 64-256
- C6: on/off
- Pinning: pinned/unpinned

### 5.2 Training with Variable-Length Sequences (Dynamic Batching)

**Priority: HIGH -- easiest direct contrast with the current regular-training results.**

**Description:** Modify the training script to use variable-length sequences WITHOUT padding. Group sequences by length into buckets, but shuffle the bucket order so consecutive batches have very different sequence lengths.

**Why idle windows are irregular:**
- GPU compute time scales roughly quadratically with sequence length (self-attention).
- A batch of 64-token sequences completes forward+backward in ~0.3s; a batch of 512-token sequences takes ~2.5s.
- After each batch, the CPU briefly wakes (data loading, kernel launch), then waits for the next GPU compute phase.
- The idle window after a short-sequence batch is short; after a long-sequence batch it is long.
- With shuffled bucket order, consecutive idles alternate between short and long unpredictably.

**Expected idle pattern:**
- High variance (CV > 1) in idle duration.
- The menu governor's EWMA predictor will constantly lag behind: after several short batches it predicts short idle (misses C6 opportunity on next long batch), after several long batches it predicts long idle (over-commits to C6 on next short batch).

**Implementation difficulty: LOW.** Modify `llm_train.py` to use a dataset with diverse lengths (e.g., C4 or SlimPajama) and a variable-length sampler. PyTorch/HuggingFace `DataCollatorWithPadding` with `padding=False` and a custom `BatchSampler` that shuffles length buckets.

### 5.3 RLHF / PPO Training Pipeline

**Priority: HIGH -- multi-phase structure is fundamentally different from vanilla training.**

**Description:** Run a Proximal Policy Optimization (PPO) training loop for LLM alignment using the `trl` library (TRL: Transformer Reinforcement Learning). The pipeline has three distinct phases per iteration.

**Why idle windows are irregular:**
- **Phase 1 -- Generation:** The policy model generates responses autoregressively. Each token requires a short GPU kernel + CPU scheduling. The number of output tokens varies per prompt. CPU is busy managing the generation loop.
- **Phase 2 -- Reward scoring:** The reward model runs a single forward pass per response. GPU compute time depends on response length (which varies). This is a batch-mode forward pass -- more similar to regular training.
- **Phase 3 -- PPO update:** Standard forward, backward, optimizer step on the policy model using the computed advantages. This looks like regular training (periodic, long idle windows).

The transition between phases creates a **regime change** in the idle pattern. The governor is calibrated on Phase 3's long idles, then Phase 1 starts with rapid, short GPU kernels. The governor will initially over-predict idle duration in Phase 1, entering C6 when it should stay in C1 or C1E.

**Expected idle pattern:**
- Non-stationary: three distinct regimes per PPO iteration.
- Phase 1 (generation): many short wakes (100-500 us), high frequency.
- Phase 2 (reward): moderate idles (1-3 ms), medium frequency.
- Phase 3 (PPO): long idles (5-15 ms), low frequency.
- The governor must re-calibrate at every phase transition -- but its EWMA has a fixed decay rate that may be too slow.

**Implementation difficulty: MEDIUM.** Use `trl` library with TinyLlama as policy, a small reward model (or the same model with a value head). TRL handles the multi-phase loop. Memory might be tight with two models on 16 GB V100s, but TinyLlama-1.1B is small enough to double up with gradient checkpointing.

### 5.4 GAN Training (Generator-Discriminator Alternation)

**Priority: MEDIUM -- clean alternating structure, well-understood.**

**Description:** Train a GAN (e.g., DCGAN or StyleGAN2-ADA) on CIFAR-10 or LSUN. The training loop alternates between discriminator and generator updates.

**Why idle windows are irregular:**
- The discriminator forward+backward is typically faster (simpler architecture or fewer layers).
- The generator forward+backward is slower (generates images, then runs through discriminator).
- If using WGAN-GP, the discriminator runs N_critic iterations (often 5) per generator iteration, creating a repeating 5:1 pattern.
- Gradient penalty computation (used in WGAN-GP) involves second-order derivatives -- more GPU compute, but irregular depending on the penalty method.

**Expected idle pattern:**
- Repeating asymmetric pattern: 5 short idles (discriminator) followed by 1 long idle (generator).
- The menu governor's exponential average will converge to a value between the short and long idles, making wrong decisions for both.
- Not truly unpredictable (the pattern repeats), but the governor does not detect periodicity of period > 1.

**Implementation difficulty: LOW.** Standard PyTorch GAN implementations are widely available. DCGAN on CIFAR-10 runs on a single V100 in minutes.

### 5.5 Heavy CPU-Side Data Augmentation (Computer Vision)

**Priority: MEDIUM -- different CPU/GPU utilization balance.**

**Description:** Train a ResNet-50 on ImageNet (or ImageNet subset) with aggressive data augmentation: RandAugment, CutMix, MixUp, random erasing, color jitter. Use many DataLoader workers so the CPU is actively preprocessing during GPU compute.

**Why idle windows are irregular:**
- Different augmentation operations take wildly different CPU time: a horizontal flip is ~1 us; random erasing with alpha blending is ~50-200 us; MixUp requires loading and blending two images.
- DataLoader workers run on CPU cores and produce batches asynchronously. When augmentation is heavy, workers take longer -- the GPU may stall waiting for the next batch (CPU becomes the bottleneck intermittently).
- This creates a CPU usage pattern where some cores are frequently active (DataLoader workers) while others are idle but get interrupted by worker thread scheduling.

**Expected idle pattern:**
- Bimodal across cores: DataLoader worker cores have short, frequent idles (50-500 us); other cores have long idles.
- On worker cores, the idle duration depends on which augmentation is applied to the current sample -- this is **random** and cannot be predicted from history.
- When the DataLoader falls behind, GPU utilization drops and CPU utilization spikes -- creating transient bursts.

**Implementation difficulty: LOW.** Standard torchvision training with `timm` library augmentations. ResNet-50 fits trivially on V100.

### 5.6 Graph Neural Network Training with Variable-Size Subgraphs

**Priority: MEDIUM-LOW -- strong irregularity but less mainstream.**

**Description:** Train a GNN (e.g., GraphSAGE or GAT) on a large graph dataset (ogbn-products, Reddit) using mini-batch subgraph sampling (PyTorch Geometric's `NeighborLoader`).

**Why idle windows are irregular:**
- Each mini-batch samples a different subgraph. The number of edges (and hence computation) varies dramatically depending on which seed nodes are selected and the local graph density.
- Scatter/gather operations in message passing have data-dependent latency.
- CPU-side neighbor sampling takes variable time per batch depending on node degrees.
- The GNN forward pass time varies per batch because the adjacency structure changes.

**Expected idle pattern:**
- Very high coefficient of variation in idle duration (CV > 2 plausible for power-law degree distributions).
- No periodicity -- each batch is structurally unique.
- CPU is more actively involved than in standard DNN training (sampling, edge index construction).

**Implementation difficulty: MEDIUM.** Requires PyTorch Geometric installation. ogbn-products or Reddit dataset. V100 can handle this easily.

### 5.7 Object Detection Training (Variable-Work-Per-Image)

**Priority: MEDIUM-LOW -- data-dependent compute is the key property.**

**Description:** Train Faster R-CNN or YOLO on COCO. Object detection models have data-dependent compute: the Region Proposal Network generates a variable number of proposals per image, and the detection head processes each proposal.

**Why idle windows are irregular:**
- Images with many objects generate more region proposals -> more computation in the RoI head.
- Non-Maximum Suppression (NMS) runs on CPU and is data-dependent (more proposals = more NMS work).
- Loss computation varies with the number of ground-truth objects per image.
- The result is variable GPU compute time per image/batch AND variable CPU work per batch.

**Expected idle pattern:**
- Moderate variance in idle duration, correlated with image complexity.
- CPU-side NMS creates additional short wakes between GPU phases.

**Implementation difficulty: MEDIUM.** Use Detectron2 or mmdetection. COCO dataset required. Fits on V100.

### 5.8 Periodic Evaluation During Training (Phase-Interrupted Training)

**Priority: LOW but free -- can be added to ANY of the above.**

**Description:** Run training with periodic evaluation every N steps (e.g., every 10 steps, run a full validation pass). The evaluation phase has different characteristics: no backward pass, different batch size, potentially different data pipeline.

**Why idle windows are irregular:**
- Training steps have one idle pattern (forward + backward + sync).
- Evaluation steps have a different pattern (forward only, no gradient sync, possibly larger batch).
- The transition between training and evaluation is abrupt.
- If evaluation runs on a validation dataset with different sequence lengths, the idle pattern changes further.

**Expected idle pattern:**
- Periodic regime changes at every N-step boundary.
- The governor re-calibrates at each transition, but the calibration from the previous regime is wrong.

**Implementation difficulty: NEGLIGIBLE.** Add `--eval_steps 10 --evaluation_strategy steps` to the existing training script.

---

## 6. Prioritized Experiment Roadmap

### Phase 1: Complete the Factorial (1 run, ~30 min)

| Exp | Description | Purpose |
|-----|-------------|---------|
| E4 | 4-GPU, unpinned, C6 on, no save | Complete the 2x2; measure migration x C6 interaction |

Fix the ftrace/idle-event tracing issue from E3 before running E4.

### Phase 1b: DataLoader Parameter Sweep (same workload, zero new code)

This sweep is **high priority** because it requires NO new workload, uses the existing profiling infrastructure, and directly controls how many CPU cores are in the "hard bimodal" idle regime versus the "easy mostly-idle" regime. The current baseline uses `num_workers=4, prefetch=2`.

| Exp | num_workers | prefetch | Expected idle pattern change |
|-----|-------------|----------|------------------------------|
| E4a | 0 | N/A | No overlap. CPU blocks GPU during loading. Most periodic pattern -- governor's best case. GPU util drops. |
| E4b | 1 | 2 | One core bimodal, all others clean. Minimal governor stress. |
| E4c | 4 | 2 | Current baseline (E2/E3). Reference point. |
| E4d | 8 | 2 | Every physical core on socket 0 has a worker. Workers compete for CPU. Shorter, more fragmented idles. |
| E4e | 16 | 2 | Workers exceed physical cores. Heavy context switching, migrations, very short unpredictable idles. |
| E4f | 4 | 1 | Workers produce one batch ahead. Short idle between produces. Less bursty. |
| E4g | 4 | 4 | Workers fill deep queue in bursts, then sleep long. Bursty: long sleep → sudden wake when queue drains. |
| E4h | 4 | 8 | Very deep queue. Workers do intense burst, then long C6-worthy sleep. Abrupt wake-ups are hard to predict. |

Run all with: pinned socket 0, C6 enabled, no save (same as E3 baseline for comparison).

**What to look for:**
- How does the fraction of cores with bimodal idle distributions change with num_workers?
- Does high prefetch create the hypothesized "burst then sleep" pattern? If so, does the governor enter C6 during sleep and pay wake-up penalty?
- At num_workers=16, do migrations spike? Does the governor give up on C6 entirely?
- What is the GPU utilization and training throughput impact? (If num_workers=0 tanks GPU util, that quantifies the CPU-side pipeline's contribution.)
- Per-core idle event CV and autocorrelation as a function of num_workers.

### Phase 2: Contrast Workloads -- The Core Moat (3-4 runs, ~2-3 hours each)

| Exp | Workload | Key property | Expected governor failure mode |
|-----|----------|--------------|-------------------------------|
| E5 | LLM inference serving (vLLM) | Trimodal idle distribution | Single-value predictor cannot represent three modes |
| E6 | Variable-length training | High-variance step duration | EWMA lags behind length changes |
| E7 | RLHF/PPO training | Multi-phase non-stationarity | Calibration from Phase 3 is wrong for Phase 1 |
| E8 | GAN training (WGAN-GP, 5:1) | Repeating asymmetric pattern | Average converges to wrong intermediate value |

### Phase 3: Augmented Experiments (2-3 runs)

| Exp | Workload | Key property |
|-----|----------|--------------|
| E9 | Heavy augmentation (ResNet-50 + RandAugment) | CPU-GPU overlap, bimodal per-core |
| E10 | GNN training (GraphSAGE on ogbn-products) | Extreme per-batch variance |
| E11 | Inference serving sweep (vary request rate) | Observe governor behavior from light to saturated load |

### Phase 4: Governor Comparison and Predictor Design (analysis + 4-6 runs)

- Switch cpuidle governor to `teo` (Timer Events Oriented) and repeat E5-E8.
- Compare menu vs teo: which governor handles which workload pattern better?
- Analyze per-core idle window autocorrelation across all workloads.
- Design and evaluate a workload-aware C-state predictor (this is the publishable contribution).

---

## 7. Moat Strategy: Building a Defensible Research Contribution

### 7.1 The narrative arc

The strongest framing for this work is NOT "C6 saves power during training" (the menu governor already handles this). The story should be:

> **GPU-accelerated workloads create a spectrum of CPU idle patterns, from trivially predictable (fixed-batch training) to fundamentally challenging (interactive inference serving, RLHF). The Linux menu governor is well-suited to the easy end of this spectrum but systematically fails at the hard end, leaving significant power savings on the table or -- worse -- introducing latency penalties from wrong C-state decisions. We characterize this spectrum, quantify the governor's failure modes, and show how workload-specific hints can improve C-state selection.**

### 7.2 What constitutes the moat

1. **Characterization breadth:** No prior work has systematically profiled CPU idle patterns across diverse GPU workloads (training vs. inference vs. RLHF vs. GAN vs. augmentation-heavy). Building this dataset is the moat. Others can replicate individual experiments, but the **comprehensive taxonomy** is your contribution.

2. **Quantified governor failure:** For each workload, compute:
   - The **oracle C-state** (knowing the true idle duration, what C-state should have been chosen).
   - The **actual governor decision** (from cpuidle sysfs deltas and idle events).
   - The **energy gap** = (energy with governor decisions) - (energy with oracle decisions).
   - The **latency penalty** = count of events where C6 was entered but the wake-up came before the break-even time (wasted transition + 133 us latency tax).
   This creates a quantitative "governor quality score" per workload that nobody else has published.

3. **Workload taxonomy by predictability:** Classify workloads along a predictability axis:
   - Compute the **autocorrelation** of consecutive idle window durations at lags 1-10.
   - Compute the **coefficient of variation** (CV = std/mean) of idle durations.
   - Plot CV vs. autocorrelation(1) for each workload. This creates a 2D map of workload difficulty.
   - Regular training will be in the "low CV, high autocorrelation" corner (easy).
   - Inference serving will be in the "high CV, low autocorrelation" corner (hard).
   - This plot is the visual moat.

4. **Cross-governor analysis:** Compare menu vs. teo governors across all workloads:
   - Menu uses corrected-mean with typical-interval heuristic.
   - TEO uses timer-events and bins idle durations into ranges.
   - Show that neither governor dominates -- each has workloads where it is better/worse.
   - This motivates a workload-aware approach.

5. **Actionable insight -- hints from the GPU runtime:** The key differentiator for a custom predictor:
   - The CPU *can know* something the governor cannot: whether a GPU kernel is about to finish (via GPU completion interrupts, CUDA event queries, or NVML polling).
   - During inference decode, the GPU kernel for each token is ~1-2 ms. The CPU can predict the next wake-up by knowing the kernel duration from the previous token.
   - During training, the step boundary is predictable from the step timer.
   - A hint-based predictor that feeds GPU timing information to the cpuidle decision could outperform both menu and teo.
   - This is the publishable prototype.

### 7.3 Metrics to collect for every experiment

To support the analysis above, EVERY future experiment should collect:

| Data | Tool | Purpose |
|------|------|---------|
| Per-core idle events (enter/exit timestamps) | ftrace `power:cpu_idle` | Idle window duration distribution, autocorrelation, CDF |
| Per-core C-state sysfs deltas | cpuidle before/after snapshots | Requested vs actual residency |
| RAPL package energy | rapl_sampler | Total and per-socket energy |
| GPU utilization + power (100ms) | NVML via gpu_sampler | GPU activity timeline |
| GPU kernel timeline (if feasible) | `nsys profile` or CUPTI | Precise kernel start/end for correlation |
| CPU frequency events | ftrace `power:cpu_frequency` | Frequency scaling interaction with C-states |
| Migration events | ftrace `sched:sched_migrate_task` | Migration-induced short wakes |
| Training/serving step timestamps | Application-level logging | Step boundary correlation |
| Request arrival/completion times (inference) | Application-level logging | Request-level idle analysis |

### 7.4 What NOT to chase

- Do not try to propose a full kernel-level cpuidle governor implementation. That is a much larger engineering effort and reviewers will question whether it is practical.
- Do not focus on package C-states (PC6, etc.). Core C-states are sufficient and more controllable.
- Do not pursue workloads that require hardware you don't have (e.g., InfiniBand multi-node, AMD EPYC with different C-state hierarchy). Stay on the CloudLab V100 node.
- Do not over-index on absolute power savings numbers. The insight is about the *pattern* -- the governor's decision quality -- not the Watts saved. The Watts will scale with the platform; the insight generalizes.

---

## 8. Detailed Experiment Specifications

### E4: C6 Enabled + Unpinned (completes factorial)

```
cmd: cd /users/sorendu/pradyut/18742_Profiler && \
     /users/sorendu/pradyut/llm_profiling/bin/deepspeed llm_train_nosave.py \
     --num_workers 4 --prefetch 2
pinning: none (no taskset)
C-states: enable C3 + C6 on all cores
    for i in $(seq 0 31); do
      echo 0 > /sys/devices/system/cpu/cpu$i/cpuidle/state3/disable
      echo 0 > /sys/devices/system/cpu/cpu$i/cpuidle/state4/disable
    done
profiler flags: trace_idle_events=true, trace_sched_migrate=true,
                trace_cpu_frequency=true, cpuidle_snapshot=true,
                msr_snapshot=true
important: fix ftrace buffer size to avoid the E3 data loss:
    increase trace buffer or reduce trace duration
```

### E5: LLM Inference Serving (vLLM)

```
server:
    pip install vllm
    python -m vllm.entrypoints.openai.api_server \
        --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
        --tensor-parallel-size 4 \
        --gpu-memory-utilization 0.85

client (synthetic load generator):
    # Poisson arrivals, variable prompt lengths
    import numpy as np, requests, time
    rate = 2.0  # requests/s -- sweep: 0.5, 1, 2, 5, 10
    prompt_lengths = np.random.randint(32, 512, size=500)
    for length in prompt_lengths:
        prompt = generate_prompt(length)
        requests.post(server_url, json={...})
        time.sleep(np.random.exponential(1.0 / rate))

pinning: test both pinned and unpinned
C-states: test both C6-on and C6-off
profiler: full suite (idle events, migrations, RAPL, GPU, cstate)
duration: ~10 minutes per rate setting
sweep: 5 rates x 2 pinning x 2 C-state = 20 runs
```

### E6: Variable-Length Training

```
modification to llm_train_nosave.py:
    - Load a dataset with diverse sequence lengths (e.g., C4 or SlimPajama subset)
    - Use DataCollatorForLanguageModeling with padding=False
    - Custom BatchSampler that groups by length bucket, then shuffles bucket order
    - This ensures consecutive batches have DIFFERENT sequence lengths

sequence length distribution: uniform(64, 512) or sampled from C4
batch size: dynamic (pack to a max token budget of ~4096 tokens/batch)
steps: 100
pinning: test pinned (socket 0)
C-states: test C6-on and C6-off
```

### E7: RLHF/PPO Training

```
pip install trl peft
from trl import PPOTrainer, PPOConfig
config = PPOConfig(
    model_name="TinyLlama/TinyLlama-1.1B-Chat-v1.0",
    batch_size=8,
    mini_batch_size=2,
    ppo_epochs=2,
    learning_rate=1e-5,
)
# Use a small reward model or sentiment classifier as reward
# Run for ~50 PPO iterations
# Profile each phase separately if possible
```

### E8: GAN Training (WGAN-GP)

```
# DCGAN or StyleGAN2-ADA on CIFAR-10
# Key: n_critic = 5 (discriminator iterations per generator iteration)
# This creates the asymmetric 5:1 pattern
# Run for 1000 generator iterations
# Profile throughout
```

---

## 9. Analysis Plan (Post-Experiment)

For each completed experiment, produce:

1. **Idle window duration histogram** (log-scale x-axis, linear y-axis). Overlay the C6 break-even threshold (600 us) as a vertical line. Compare shapes across workloads.

2. **Idle window autocorrelation plot** (lag 1-20). High autocorrelation = predictable = easy for governor. Low = unpredictable = hard.

3. **CV vs. autocorrelation(1) scatter plot** across all workloads. This is the "workload difficulty map."

4. **Governor decision quality:**
   - For each idle event, compare actual state (from sysfs delta attribution) vs. oracle state (computed from known idle duration and C-state latencies/break-even).
   - Compute fraction of events where governor chose a worse-than-optimal state.
   - Separate into "too shallow" (wasted power) and "too deep" (latency penalty) errors.

5. **RAPL energy comparison** across workloads and C-state configurations.

6. **Per-phase analysis** for RLHF: separate idle statistics by generation/reward/PPO phase. Show the governor's lag at phase transitions.

7. **Inference serving: latency vs. power tradeoff curve.** For each request rate, plot P99 latency vs. package power. Show that C6-on reduces power but may increase tail latency at high rates.

---

## 10. Timeline Estimate

| Week | Activity |
|------|----------|
| 1 | Fix ftrace tracing. Run E4 (unpinned+C6). Run E5 (inference serving, 2-3 rate settings). |
| 1-2 | Run E6 (variable-length training). Run E8 (GAN). |
| 2 | Run E7 (RLHF/PPO). Begin analysis scripts (histograms, autocorrelation). |
| 2-3 | Run E9-E11 if time permits. Complete analysis suite. |
| 3 | Write up results. Produce the workload difficulty map. Describe predictor design. |

---

## 11. Summary of Open Questions

1. **Does the migration rate interact destructively with C6?** (E4 will answer.)
2. **Does inference serving create the hypothesized trimodal idle distribution?** (E5 will answer.)
3. **How fast does the menu governor re-calibrate after a phase transition?** (E7 will answer.)
4. **Is the TEO governor better than menu for any of these workloads?** (Phase 4 will answer.)
5. **Can GPU kernel completion times be used as a hint for C-state selection?** (Analysis of GPU trace vs. idle event correlation will answer.)
6. **What is the actual energy gap between the governor's decisions and the oracle?** (Post-experiment analysis will answer.)

---

## Appendix A: Available cpuidle States on This Platform

| State | Name | Latency (us) | Description |
|-------|------|--------------|-------------|
| state0 | POLL | 0 | Busy-wait polling |
| state1 | C1 | 2 | MWAIT 0x00, core clock gated |
| state2 | C1E | 10 | MWAIT 0x01, core clock gated + voltage reduced |
| state3 | C3 | 40 | MWAIT 0x10, L1/L2 flushed, core power gated |
| state4 | C6 | 133 | MWAIT 0x20, full core power down, state saved to LLC |

Break-even times (approximate, 2x exit latency as rule of thumb):
- C3: ~80 us (idle windows > 80 us should use C3 over C1E)
- C6: ~266 us minimum, ~600 us for meaningful savings (conservative estimate from kernel docs)

## Appendix B: Menu Governor Internals (Relevant to Failure Mode Analysis)

The menu governor (`drivers/cpuidle/governors/menu.c`) uses:

1. **Predicted idle duration** = `data->next_timer_event` corrected by `data->correction_factor`.
2. **Correction factor** = exponentially weighted ratio of (actual idle / predicted idle) over recent history. Decay constant is fixed in the kernel, typically converging in ~10-20 idle events.
3. **Typical interval** = the governor maintains a small array of recent idle durations and checks if they cluster near a "typical" value. If so, it uses the typical value instead of the corrected prediction. This heuristic helps with periodic workloads but HURTS with multimodal distributions (it picks the mode closest to the typical, ignoring other modes).
4. **Latency constraint** = the governor respects the `pm_qos_request` latency constraint. If a device or driver has set a strict latency requirement, deeper states are excluded.

**Key pathologies:**
- For bimodal distributions (modes at 100 us and 5000 us), the typical-interval heuristic might lock onto one mode and ignore the other, systematically choosing the wrong C-state for ~50% of events.
- For non-stationary patterns, the correction factor adapts with a fixed time constant. If the regime changes faster than this time constant (~10-20 events), the governor is perpetually miscalibrated.
- The governor has no concept of "workload phase" -- it treats every idle event as coming from the same stationary process.
