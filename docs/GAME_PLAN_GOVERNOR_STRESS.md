# Game Plan: Stressing the Menu Governor Into Reduced C6 Selection

**Date:** April 13, 2026
**Context:** 18-742 Advanced Computer Architecture — CPU Power Management for GPU ML Workloads

---

## 1. Where We Stand

We ran 16 experiments (4 workloads × 4 conditions) and found the menu governor achieves
**~96% C6 selection accuracy** when C6 is available. The performance gains (10–39%) from
enabling C6 come from **thermal budget transfer** (CPU saves watts → GPU gets more headroom),
not from governor intelligence.

**Why the governor isn't failing:**

- The Linux kernel runs at **250 Hz** → timer tick every **4 ms**
- **79%** of all idle events are exactly 3.8–4.2 ms (the tick wakeup)
- C6 target residency on this hardware is **276 µs** (exit latency 92 µs)
- A 4 ms idle is **15× the C6 threshold** — the prediction is trivially easy
- The governor always predicts "long idle," always picks C6, and is always right

**The research gap:** We need workloads where the governor genuinely struggles — where it
either avoids C6 when it should enter it (wasting power), or enters C6 when it shouldn't
(paying a latency penalty from premature wakeup).

---

## 2. When Does the Governor Reduce C6 Selection?

The menu governor avoids C6 when:

1. Its **predicted idle** (corrected-mean of 8 recent samples) falls below the C6
  target residency (276 µs)
2. The **typical-interval heuristic** locks onto a short-idle mode, dragging the
  prediction down
3. The **correction factor** has been suppressed by a sequence of over-predictions
  (governor entered C6 but was woken early)
4. A **pm_qos latency constraint** from a device driver excludes C6

The documented **"idle virus"** from the Powernightmares paper (Euro-Par 2017) is
exactly this: repeated short task bursts fill the 8-entry history with short intervals,
and on tickless kernels nothing corrects the misprediction — the governor locks into C1E
indefinitely, wasting 30–40% more power.

---

## 3. Two-Pronged Strategy

Two independent levers increase the probability of governor failure. Combining them
maximizes it.

### Prong 1: Remove the Timer Tick (`nohz_full`)

The 4 ms tick is the "training wheel" that makes every idle long enough for C6.
Removing it exposes the raw workload idle rhythm to the governor. This single change
transforms ALL four existing workloads from "trivially easy" to "potentially hard."

### Prong 2: Run Workloads With Natural Sub-Millisecond Idle Windows

Certain workloads produce idle durations that are intrinsically short or bimodal,
pushing events into the 100–600 µs ambiguous zone where the governor must genuinely
predict — even without `nohz_full`.

---

## 4. Experiment Plan (Prioritized)

### 4.1 Experiment A — `CUDA_LAUNCH_BLOCKING=1` on Existing Workloads


|                  |                                                   |
| ---------------- | ------------------------------------------------- |
| **Effort**       | Zero. Set one environment variable before launch. |
| **Cluster time** | ~2 hours (8 runs)                                 |
| **New code**     | None                                              |


**What it does:** Forces every CUDA kernel launch to be synchronous. Instead of the
CPU queuing a batch of kernels and idling for the entire GPU phase, the CPU now does:

```
launch kernel₁ → idle (wait for kernel₁) → launch kernel₂ → idle (wait for kernel₂) → ...
```

Each idle = one GPU kernel's execution time. GPU kernels within a single training step
have **highly variable** durations — a small pointwise op might take 50 µs, a large
GEMM 2 ms. The governor sees a rapid sequence of unpredictable idle durations spanning
the ambiguous zone.

**Run matrix:** 4 workloads × C6 on/off = **8 runs.** Skip pinning (orthogonal).

```bash
# Example: RL with CUDA_LAUNCH_BLOCKING
export CUDA_LAUNCH_BLOCKING=1
sudo python3 /users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py \
    --cmd "/users/sorendu/pradyut/rl_venv/bin/python /users/sorendu/pradyut/workload/rl_train.py \
           --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 \
           --output_dir /tmp/rl_out" \
    --output /users/sorendu/experiments/results/e7_rl/rA_clb_c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --perf_duration 60 --perf_interval 1 \
    --cpuidle_snapshot true --msr_snapshot true --gpu_backend nvidia-smi
```

**Expected outcome:**

- Many more idle events per run (hundreds of thousands → millions)
- Much shorter median idle duration (4 ms → sub-ms)
- High coefficient of variation, low autocorrelation
- C6 residency should drop significantly — many idles are genuinely too short
- Training will be slower (synchronous launches kill pipelining), but the idle
pattern is the data we need, not the throughput

**Why this is Priority 1:** It requires zero setup, runs on the existing infrastructure,
and produces the most dramatically different idle distribution of any approach. If the
governor still picks C6 for 99% of events under `CUDA_LAUNCH_BLOCKING`, that itself
is an interesting finding (governor over-predicts → latency penalty on short kernels).

---

### 4.2 Experiment B — High-Rate vLLM Serving (50–100 req/s)


|                  |                                                           |
| ---------------- | --------------------------------------------------------- |
| **Effort**       | Change one CLI flag (`--rate`). May need shorter prompts. |
| **Cluster time** | ~1 hour (6–8 runs)                                        |
| **New code**     | None                                                      |


**What it does:** At 2 req/s the server is 95%+ idle between requests — easy C6.
At 50+ req/s, the CPU is almost continuously busy with HTTP handling, tokenization,
KV-cache management, and kernel scheduling. Idle windows shrink to hundreds of
microseconds between request-processing bursts.

**Why it stresses the governor:** Idle windows become sub-millisecond and are driven
by Poisson inter-arrival variance — sometimes two requests arrive 100 µs apart
(no time for C6), sometimes 800 µs (maybe C6), sometimes 2 ms (definitely C6).
The governor must predict from a noisy, high-variance distribution.

**Run matrix:** 3–4 rates (10, 25, 50, 100 req/s) × C6 on/off = **6–8 runs.**
Use shorter prompts to sustain high rates:

```bash
# Start server (same as before)
source /users/sorendu/pradyut/vllm_venv/bin/activate
python -m vllm.entrypoints.openai.api_server \
    --model meta-llama/Llama-3.2-1B-Instruct --port 8000 &

# Load generator at high rate
python /users/sorendu/experiments/18742_Profiler/workload/vllm_load_generator.py \
    --server http://localhost:8000 \
    --rate 50 \
    --duration 180 \
    --prompt-len-min 16 --prompt-len-max 128 \
    --max-tokens-min 16 --max-tokens-max 64 \
    --output /path/to/output.jsonl --seed 42
```

**Expected outcome:** As rate increases:

- C6 residency fraction drops from ~99% toward a lower value
- Governor mistake rate rises (more over-predictions where C6 was entered but
wakeup came before break-even)
- At some rate, a "crossover" where C6 selection becomes harmful to tail latency
- This crossover rate is a key finding for the paper

---

### 4.3 Experiment C — `nohz_full` Rerun of Existing Workloads


|                  |                                                         |
| ---------------- | ------------------------------------------------------- |
| **Effort**       | Kernel boot parameter change + reboot. No code changes. |
| **Cluster time** | ~2 hours (8 runs) + reboot overhead                     |
| **New code**     | None                                                    |


**What it does:** Disables the periodic timer tick on specified cores when they
have ≤1 runnable task. Idle durations are now set entirely by workload rhythm —
GPU kernel times, data loading, network I/O — not the artificial 4 ms tick.

**Prerequisites:**

```bash
# Verify kernel support
grep CONFIG_NO_HZ_FULL /boot/config-$(uname -r)
# Should show: CONFIG_NO_HZ_FULL=y
```

**Setup:**

```bash
# Add to GRUB cmdline
sudo vi /etc/default/grub
# Append to GRUB_CMDLINE_LINUX_DEFAULT:
#   nohz_full=0-9,20-29
sudo update-grub
sudo reboot
```

**Why this is transformative:** The massive 4 ms spike that dominates every idle
distribution **disappears**. The governor sees the true multimodal structure of
each workload's idle pattern — GPU kernel durations, data loading gaps, phase
transitions. It must now predict from a diverse, workload-driven distribution
instead of the uniform "always ~4 ms" signal.

**Run matrix:** Rerun RL (E7) and vLLM (E5) first (most promising), then GAN
and GNN if results are interesting. 2 workloads × 4 conditions = **8 runs.**

**Power combination — `nohz_full` + `CUDA_LAUNCH_BLOCKING=1`:** This is the
**maximum stress** scenario. Every GPU kernel becomes a separate idle event,
and there's no timer tick to regularize the pattern. The governor faces
genuinely unpredictable sub-millisecond idle windows.

**Expected outcome:**

- Idle distributions shift from the massive 4 ms spike to a spread across
100 µs – 100 ms
- Governor accuracy drops from 96% to something significantly lower
- RL in particular should show dramatic phase-dependent idle patterns
(rollout generation vs. reward scoring vs. PPO update)

---

### 4.4 Experiment D — DLRM Inference at Batch=1


|                  |                                                                 |
| ---------------- | --------------------------------------------------------------- |
| **Effort**       | New venv + install `torchrec`. Write or adapt inference script. |
| **Cluster time** | ~2 hours setup + runs                                           |
| **New code**     | Inference driver script                                         |


**What it does:** DLRM (Deep Learning Recommendation Model) inference consists of
hundreds of tiny GPU kernels per query — embedding lookups (~~50–200 µs each)
followed by small MLP layers (~~100–500 µs). At batch=1, there's no batching to
amortize overhead.

**Why it stresses the governor:** Each kernel is a separate CPU→GPU→CPU
round-trip. The idle during each kernel is sub-millisecond and varies by
embedding table (some small/fast, some large/slow). The governor sees a rapid
sequence of 50–500 µs idles — right in the C6 ambiguous zone.

**Real-world motivation:** DLRM is Meta's production recommendation model.
MLPerf uses it as a standard benchmark. Inference at batch=1 represents
latency-sensitive real-time serving (ad ranking, feed ranking) — a massive
production workload class.

```bash
# Setup
python3 -m venv /users/sorendu/pradyut/dlrm_venv
source /users/sorendu/pradyut/dlrm_venv/bin/activate
pip install torchrec fbgemm-gpu torch

# Run inference with synthetic data
python dlrm_inference.py --batch_size 1 --num_queries 10000
```

**Run matrix:** Batch=1 and batch=16 (for contrast) × C6 on/off = **4 runs.**

---

### 4.5 Experiment E — BurstGPT Trace Replay Through vLLM


|                  |                                                             |
| ---------------- | ----------------------------------------------------------- |
| **Effort**       | Download BurstGPT traces (~400 MB). Write a replay adapter. |
| **Cluster time** | ~1 hour                                                     |
| **New code**     | Trace replay script                                         |


**What it does:** Replays real production LLM serving patterns from BurstGPT
(10.3M traces, 213 days, Azure OpenAI GPT service) through the existing vLLM
server — with documented 20-minute regime shifts, API-vs-conversation bimodality,
and "burstiness doubling" events.

**Why it matters:** This is the most rigorous adversarial test. The compass
artifact identifies BurstGPT as "near-ideal adversarial" because:

- Gamma-distributed inter-arrival times shift every ~20 minutes — faster than
the correction factor's exponential decay (DECAY=4) can adapt
- API traffic (~~0.21 RPS) vs. conversation traffic (~~0.019 RPS) creates bimodal
idle distributions
- Request load can double within a 5-minute window (ramp-then-cliff)

```bash
# Download
git clone https://github.com/HPMLL/BurstGPT
# Extract inter-arrival times, feed to load generator
python replay_burstgpt.py \
    --trace BurstGPT/data/conversation_log.csv \
    --server http://localhost:8000 \
    --duration 600
```

**Run matrix:** 2–3 trace segments (bursty period, quiet period, regime
transition) × C6 on/off = **4–6 runs.**

---

## 5. Analysis Framework

For **every** new experiment, compute and produce:

### 5.1 Idle Duration Distribution

PDF/CDF on log scale. Overlay two vertical reference lines:

- **276 µs** — C6 target residency (minimum worthwhile idle for C6)
- **~600 µs** — conservative break-even (where C6 energy savings clearly outweigh
transition cost)

Compare shapes vs. the existing 4 ms spike from baseline experiments.

### 5.2 Governor Decision Quality Score

For each idle event in `idle_events.csv`:


| Actual Idle Duration | Oracle Decision | If Governor Chose C6                                         | If Governor Chose C1E                    |
| -------------------- | --------------- | ------------------------------------------------------------ | ---------------------------------------- |
| < 276 µs             | C1E             | **Over-predict** (latency penalty, wasted transition energy) | Correct                                  |
| 276–600 µs           | Ambiguous       | Risky but defensible                                         | Conservative but defensible              |
| > 600 µs             | C6              | Correct                                                      | **Under-predict** (wasted power savings) |


Compute:

- **Over-predict rate** = fraction of C6 picks where idle < 276 µs  
- **Under-predict rate** = fraction of C1E picks where idle > 600 µs
- **Energy gap** = Σ(wasted transition energy from over-predictions) + Σ(missed
savings from under-predictions)

### 5.3 Predictability Metrics — The Workload Difficulty Map

For each experiment, compute:

- **Coefficient of Variation** (CV = σ/μ) of idle durations — high = unpredictable
- **Autocorrelation at lag 1** — low = unpredictable

Plot CV (y-axis) vs. autocorrelation at lag 1 (x-axis) as a scatter plot.
Each point = one workload/condition. This is the **visual centerpiece** of the paper:

```
         High CV
            │
            │   DLRM batch=1    High-rate vLLM
            │       ●               ●
            │
            │         nohz_full RL
            │              ●
            │
            │   CLB GAN
            │      ●
            │                    Baseline RL
            │                        ●
            │                    Baseline vLLM
            │                        ●
            │                    Baseline GAN
            │                        ●
            └────────────────────────────── High Autocorrelation
         (Hard for governor)        (Easy for governor)
```

Existing workloads cluster in the easy corner (low CV, high autocorrelation
because the 4 ms tick regularizes everything). New experiments should spread
into the hard corner.

### 5.4 C6 Residency Fraction (Headline Metric)

From `cpuidle_before/after.json` deltas. This is what the title question asks:
**how much does C6 utilization drop vs. the ~99% baseline?**


| Experiment                | Expected C6 Residency         | Baseline C6 |
| ------------------------- | ----------------------------- | ----------- |
| Baseline (all workloads)  | ~99%                          | ~99%        |
| CLB + existing workloads  | 30–70% (many sub-ms idles)    | ~99%        |
| High-rate vLLM (50 req/s) | 50–80%                        | ~99%        |
| nohz_full + RL            | 60–90% (phase-dependent)      | ~99%        |
| DLRM batch=1              | 10–40% (most idles too short) | ~99%        |
| nohz_full + CLB + RL      | 20–50% (maximum stress)       | ~99%        |


### 5.5 Phase-Aware Analysis (for RL)

Correlate `rl_output/phase_timestamps.jsonl` with `idle_events.csv` timestamps:

- **Rollout generation phase:** Many short GPU kernels (autoregressive decoding),
expect short idles, governor may over-commit to C6
- **Reward scoring phase:** Single forward pass, moderate idle
- **PPO update phase:** Standard training loop, long predictable idle

Show the governor's **lag at phase transitions** — how many idle events does it
take for the correction factor to recalibrate after switching from Phase 3
(long idles) to Phase 1 (short idles)?

---

## 6. Execution Order and Timeline


| Day       | What to Run                                                   | Runs | Notes                            |
| --------- | ------------------------------------------------------------- | ---- | -------------------------------- |
| **Day 1** | Exp A: `CUDA_LAUNCH_BLOCKING=1` on RL + vLLM                  | 4    | Zero setup, immediate signal     |
| **Day 1** | Exp A: `CUDA_LAUNCH_BLOCKING=1` on GAN + GNN                  | 4    | While analyzing first results    |
| **Day 2** | Exp B: High-rate vLLM (10, 25, 50, 100 req/s)                 | 8    | Need short prompts at high rates |
| **Day 2** | Begin analysis: distributions, CV, autocorrelation            | —    |                                  |
| **Day 3** | Exp C: `nohz_full` boot + rerun RL + vLLM (4 conditions each) | 8    | Reboot required                  |
| **Day 3** | Exp C+A: `nohz_full` + CLB on RL (maximum stress)             | 2    | Combine levers                   |
| **Day 4** | Exp D: DLRM setup + batch=1 inference                         | 4    | If time permits                  |
| **Day 4** | Complete analysis, produce difficulty map, write results      | —    |                                  |


**Total cluster time:** ~8–10 hours of experiment runtime across 4 days.

---

## 7. What "Success" Looks Like

### For the paper/report narrative:

1. **Baseline (existing data):** Standard ML training → governor trivially correct
  (96%+) because timer tick = easy prediction. C6 helps performance 10–39% via
   thermal budget transfer from CPU to GPU.
2. **Stress test (new experiments):** With `CUDA_LAUNCH_BLOCKING` / high-rate
  serving / `nohz_full` / DLRM, the governor faces genuinely hard predictions.
   Show:
  - C6 residency drops from ~99% to X%
  - Governor accuracy drops from 96% to Y%
  - There's a measurable energy gap of Z watts between governor and oracle
  - The workload difficulty map shows a clear easy→hard spectrum
3. **Contribution:** Characterize the failure modes, quantify the energy/latency
  cost, and show that the menu governor's 8-sample corrected-mean predictor is
   adequate for periodic GPU training but systematically fails for workloads
   with sub-millisecond idle variability or rapid regime switches.

### Minimum viable result:

Even if only **Experiment A** (`CUDA_LAUNCH_BLOCKING`) produces clear governor
degradation, that is sufficient for a strong paper contribution:

> *"We show that the Linux menu governor achieves 96% C6 accuracy for standard
> ML training (where the 250 Hz timer tick dominates idle patterns), but accuracy
> drops to X% when GPU kernel launches are synchronous, exposing the governor to
> the true sub-millisecond idle variability of ML workloads. This has direct
> implications for latency-sensitive inference serving, where idle windows are
> naturally sub-millisecond."*

---

## 8. Key References


| Paper/Source                                   | Relevance                                                                    |
| ---------------------------------------------- | ---------------------------------------------------------------------------- |
| Powernightmares (Ilsche et al., Euro-Par 2017) | Documented "idle virus" locking governor into C1E; idle power spike 74W→105W |
| Yawn (Sharafzadeh et al., APSys 2019)          | ML-based governor reduced P99 Memcached latency by 40% vs. menu              |
| Van de Ven 2010 benchmarks (LWN)               | Menu governor: only 52.9% accuracy within 2× of actual idle                  |
| Sampat (IBM, OSPM 2020)                        | Increasing history buffer 8→128 did NOT improve accuracy                     |
| Wysocki 2018 critique (LWN)                    | Three fundamental design flaws in menu governor                              |
| BurstGPT (KDD '25)                             | 10.3M traces, adversarial on every governor vulnerability axis               |
| TEO governor (Linux 5.1+)                      | Alternative governor addressing menu's correction factor inertia             |


---

## 9. Risk Mitigation


| Risk                                                           | Mitigation                                                                                                                                                       |
| -------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CUDA_LAUNCH_BLOCKING` makes training too slow to be realistic | Frame it as a **diagnostic tool** that reveals the underlying idle structure, not a production configuration. The point is the idle pattern, not the throughput. |
| `nohz_full` not supported on kernel 5.15.0-168                 | Check `CONFIG_NO_HZ_FULL` before planning around it. If not available, lean harder on Experiments A and B.                                                       |
| High-rate vLLM saturates and drops requests                    | Use shorter prompts (`--prompt-len-max 64 --max-tokens-max 32`) and increase `--max-concurrent`. Even partial saturation produces interesting idle patterns.     |
| DLRM install is complex (torchrec dependencies)                | This is Tier 3. Only pursue if Tiers 1–2 don't produce sufficient signal. The first three experiments alone can carry the paper.                                 |
| Disk fills during high-event-count runs                        | Delete `ftrace_trace.dat` and `ftrace_report.txt` after each run (CSVs retain all useful data). Check `df -h` between runs.                                      |
| ftrace sampler PID mismatch (stale processes)                  | Use `run_batch.sh` smart monitoring, or manually verify PIDs with `ps aux                                                                                        |


---

*Written: April 13, 2026*
*Status: Ready to execute. Experiment A (CUDA_LAUNCH_BLOCKING) can begin immediately with zero setup.*