# Agentic Workload Profiling — V4 (GPU Power-Gap Characterization)

This document specifies the experiments required to verify (or falsify) the hypothesis that agentic workloads leave the GPU drawing elevated power during inter-request gaps, and to quantify how much power-saving headroom actually exists before any optimization is designed or built.

**Design principle:** V4 does not build any optimization. It only characterizes the gap. The deliverable is a verdict: *does a moat exist, and if so, how large is it?*

---

## 0. Motivation and Hypothesis

### Where V3 failed

V3 targeted CPU C-state residency, but the baseline was already at 98% C6. There was no gap to close. The v3 optimizations (QoS, Align, QoS+Align) produced either no change (Align) or active regression (QoS pushed POLL to 74% and doubled CPU package power).

### What the data actually pointed at

In `results_v3/summary_table.csv` and `results_old/summary_table.csv`:

| Observation | Source | Implication |
|---|---|---|
| `gpu_power_avg_W` ≈ 48–50W per GPU during A1 runs | v3 | Per-GPU average, not total. 4-GPU system ≈ 200W. |
| `gpu_power_max_W` ≈ 90–103W per GPU | v3 | GPU is nowhere near TDP (250–300W). |
| `gpu_util_avg_pct` = 4–6% at concurrency ≥ 1 in v3 | v3 | Utilization counter is very low. |
| `gpu_idle_pct` = 75–77% (fraction of 250ms samples with util < 5%) | v3 | GPU is idle-by-util most of the run. |
| CPU `C6_residency` ≈ 98% across all workloads and configs | both | CPU idle side is already fully exploited. |

### Hypothesis (H1) — the moat we are testing

> During agentic workloads, the GPU spends a large fraction of wall-time drawing elevated power (well above the minimum-clock idle floor) while performing no useful LLM generation. A phase-aware clock-gating strategy that parks the GPU at minimum clocks between LLM requests can reduce system energy by ≥10% without adding more than 10% to end-to-end latency.

### Null hypothesis (H0) — no moat

> Either (a) the GPU's power floor at minimum clocks is very close to its current observed average (so there is nothing to save), or (b) the GPU already clocks down automatically between requests, or (c) forcing low clocks adds clock-ramp latency that wipes out any energy gain, or (d) the fraction of wall-time spent in between-request gaps is too small to matter.

V4's job is to produce enough data to reject H0 or confirm it. If H0 holds, we pivot.

---

## 1. Measurement Gaps in V3 We Must Fix

Before re-running anything, three instrumentation issues from V3 must be addressed, because without them the data cannot answer H1.

### 1.1 GPU sampling interval is too coarse

The current `profiling/gpu_sampler.py` defaults to 250ms. Tool-execution phases in agentic workloads are often 150–200ms; LLM inter-token gaps are 10–50ms; HTTP request-response gaps can be <100ms. A 250ms sampler aliases all of these into noise.

**Fix:** Add `--interval_ms 50` (or finer) as the default for V4 runs, and add a `--fast` mode sampling at 20ms for Phase-2 and Phase-4 experiments. Also record `sm_clock_MHz`, `mem_clock_MHz`, and `pstate` (already captured but not summarized).

### 1.2 Per-GPU attribution is collapsed

`summarize_runs.py` currently averages `power_W` across all rows, which pools multiple GPUs together. This hides per-GPU behavior. A workload on tp=1 leaves 3 GPUs idle; their floor power contaminates the average.

**Fix:** Report per-`gpu_idx` averages in `summary_table.csv`. Add columns `gpu0_power_avg_W`, `gpu0_power_p50_W`, `gpu0_power_p95_W`, `gpu0_sm_clock_avg_MHz`, and repeat for each GPU.

### 1.3 No correlation between GPU power and agent phase

We know per-LLM-call and per-tool-call timestamps from `event_log.jsonl`, but the summary never joins them against the GPU power timeline.

**Fix:** Add a new analysis step that, for each run, computes:
- `gpu_power_llm_busy_avg_W` — mean GPU power during timestamps covered by an LLM call
- `gpu_power_tool_busy_avg_W` — mean GPU power during timestamps covered by a tool call
- `gpu_power_gap_avg_W` — mean GPU power during timestamps covered by neither (the "between-request" gaps)
- `gap_time_frac` — fraction of wall-time classified as gap
- `gap_energy_frac` — fraction of total GPU energy spent in gap time

These three ratios directly test H1.

---

## 2. Phase 1 — Characterize the V100 Power Floor (no workload)

**Goal:** Establish the absolute lower bound of GPU power on this specific hardware. Without this, we cannot know whether the observed 49W average is near or far from the floor.

### 2.1 Protocol

For each GPU index in {0, 1, 2, 3}, with **no vLLM running and no processes on the GPU**:

```bash
# Enable persistence mode so settings stick
sudo nvidia-smi -pm 1

# Query supported clocks (record output)
nvidia-smi -q -d SUPPORTED_CLOCKS > traces_v4/floor/supported_clocks_gpu${I}.txt

# For each clock in {min, 405, 540, 810, 1005, 1245, 1380 (max)}:
for CLK in 135 405 540 810 1005 1245 1380; do
    sudo nvidia-smi -i ${I} -lgc ${CLK},${CLK}
    sleep 5   # let clock settle
    ~/agentic_venv/bin/python3 profiling/gpu_sampler.py \
        --output traces_v4/floor/gpu${I}_clk${CLK}.csv \
        --interval_ms 50 &
    SAMPLER=$!
    sleep 60
    kill ${SAMPLER}
done

sudo nvidia-smi -i ${I} -rgc  # reset
```

> Note: Clock values above are illustrative; read actual supported list from `-q -d SUPPORTED_CLOCKS` first and pick ~7 levels spanning the range.

### 2.2 Metrics to compute

- `floor_power_W` = median `power_W` at lowest locked clock, averaged over last 50s of each 60s window
- `ceiling_power_W` = median at highest locked clock
- Per-clock-level median power → gives the power-vs-clock curve

### 2.3 Pass criteria for continuing

- `ceiling_power_W − floor_power_W ≥ 20W` per GPU. If the V100 at minimum clock still draws ~40W and at maximum clock draws ~45W with no workload, there is no lever. H0 wins immediately; stop.
- System-wide floor-to-ceiling delta (4 GPUs) ≥ 80W.

---

## 3. Phase 2 — Clock-Ramp Latency (no workload, then single request)

**Goal:** Measure how long it takes the GPU to transition from minimum clock to maximum clock, and the corresponding first-token latency penalty if clocks were low when a request arrived.

### 3.1 Protocol

```bash
# Lock to minimum clock
sudo nvidia-smi -i 0 -lgc ${MIN_CLK},${MIN_CLK}

# Start vLLM
bash start_vllm.sh --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --port 8000 --tp 1

# Warmup one request at pinned low clock
curl -s http://localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"TinyLlama/TinyLlama-1.1B-Chat-v1.0","messages":[{"role":"user","content":"hi"}],"max_tokens":16}' \
    > /dev/null

# Sample GPU at 20ms
~/agentic_venv/bin/python3 profiling/gpu_sampler.py \
    --output traces_v4/rampup/run.csv --interval_ms 20 &
SAMPLER=$!

# Unlock clock and issue a request immediately
sudo nvidia-smi -i 0 -rgc
START_NS=$(date +%s%N)
curl -s http://localhost:8000/v1/chat/completions ...  # capture end_ns
END_NS=$(date +%s%N)

# Kill sampler, record wall-time
kill ${SAMPLER}
```

Repeat across 20 request sizes (max_tokens = 16, 64, 256, 1024) with:
- Always-low-clock locked
- Always-high-clock locked
- Default autoboost

### 3.2 Metrics

- `ttft_lowclock_ms` vs `ttft_autoboost_ms` — first-token latency under each clock policy, per request size
- `clock_ramp_ms` — time from unlock command to first observed `sm_clock_MHz ≥ 90% of max`

### 3.3 Pass criteria for continuing

- `clock_ramp_ms ≤ 50ms` (fast enough to react to request arrival)
- `ttft_lowclock_ms − ttft_autoboost_ms ≤ 100ms` at max_tokens=16 (the small-request worst case)

If clock ramp takes 500ms+ or low-clock TTFT is 5× autoboost, phase-aware gating is dead — we'd pay more in tail latency than we save in energy. H0 wins on the latency leg.

---

## 4. Phase 3 — Full Workload × Concurrency Sweep with High-Frequency GPU Power Sampling

**Goal:** Quantify `gap_time_frac` and `gap_energy_frac` across all workloads and concurrency levels, with enough resolution to actually see the inter-request gaps. This is the core characterization experiment.

### 4.1 Sweep matrix

| Dimension | Values |
|---|---|
| Workload | A1 (ReAct), A2 (RAG), A3 (LangChain), A4 (SWE-Agent), A5 (Reflexion) |
| Concurrency | 1, 2, 4, 8, 16 |
| Clock policy | default (autoboost only) |
| Trials | 3 |
| Total runs | 5 × 5 × 1 × 3 = **75 runs** |

Each run is ~30–60s of workload plus ~20s of setup/teardown. Total wall-time: **~2 hours**.

### 4.2 Instrumentation per run

- `gpu_sampler.py --interval_ms 50` (5× finer than V3)
- `rapl_sampler.py` unchanged
- `cstate_monitor.py` unchanged
- `ftrace_sampler.py` with `cpu_idle` AND `power_domain_target` events
- `event_log.jsonl` from workload (already captured)

### 4.3 Setup

Extend `run_experiments.sh` or create `run_concurrency_v4.sh`:

```bash
#!/bin/bash
# run_concurrency_v4.sh
CONCURRENCIES=(1 2 4 8 16)
WORKLOADS=(A1 A2 A3 A4 A5)
TRIALS=3

for WL in "${WORKLOADS[@]}"; do
  for C in "${CONCURRENCIES[@]}"; do
    for T in $(seq 1 $TRIALS); do
      TAG="${WL}_c${C}_t${T}"
      sudo ~/agentic_venv/bin/python3 profiling/profiling_orchestrator.py \
          --cmd "~/agentic_venv/bin/python3 workloads/<wl_script> \
                 --vllm_url http://localhost:8000 \
                 --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
                 --concurrency ${C} \
                 --num_tasks $((C*5)) \
                 --output traces_v4/sweep/${TAG}/workload_traces" \
          --output traces_v4/sweep/${TAG} \
          --workload_tag ${WL} \
          --cstate_config c6on \
          --interval_ms 50
      sleep 20  # cooldown
    done
  done
done
```

> Note: A2/A3/A4/A5 do not currently expose a `--concurrency` flag in the V3 workloads directory — only A1 does. **Before running, add equivalent ThreadPoolExecutor-based concurrency to each of A2–A5**, matching A1's implementation. This is a one-time code change in `workloads/`.

### 4.4 Analysis

Write `analysis/gap_analyzer.py` that, for each run directory, produces:

| Metric | How |
|---|---|
| `llm_busy_time_s` | Sum of LLM event durations from `event_log.jsonl` |
| `tool_busy_time_s` | Sum of tool event durations |
| `gap_time_s` | `duration_s − llm_busy_time_s − tool_busy_time_s` (with overlap handling for concurrent) |
| `gap_time_frac` | `gap_time_s / duration_s` |
| `gpu_power_llm_avg_W` | Per-GPU mean power during timestamps inside any LLM event window |
| `gpu_power_tool_avg_W` | Same for tool event windows |
| `gpu_power_gap_avg_W` | Same for gap timestamps |
| `gap_energy_J` | `gpu_power_gap_avg_W × gap_time_s × n_gpus` |
| `total_energy_J` | Full RAPL + GPU energy |
| `gap_energy_frac` | `gap_energy_J / total_energy_J` |

Plus distribution stats:
- Histogram of GPU power values during gap timestamps (is it bimodal? uniformly elevated?)
- Histogram of gap durations (are they mostly long enough to amortize a clock-ramp?)

Output:
- `analysis/results_v4/summary_table.csv` — one row per run, with all v3 columns plus the new ones above
- `analysis/results_v4/gap_distribution_<wl>_<c>.png` — power histogram per workload/concurrency
- `analysis/results_v4/gap_vs_concurrency.png` — `gap_energy_frac` as a function of concurrency, one line per workload

### 4.5 Pass criteria

The moat is real if at least one of:

- **Any** workload at **any** concurrency shows `gap_energy_frac ≥ 15%` AND `gpu_power_gap_avg_W ≥ floor_power_W + 15W per GPU`, OR
- The median gap duration (from histogram) is ≥ 100ms AND gap power is materially elevated.

The moat is fake if:

- Across all runs, `gap_energy_frac < 5%` (gaps don't contribute meaningful energy), OR
- `gpu_power_gap_avg_W ≈ floor_power_W` across all runs (GPU already auto-downclocks well enough).

If the data lands in the middle (5–15% gap energy), it's a narrow moat — might still be worth an engineering effort, but we record the honest number.

---

## 5. Phase 4 — Clock-Lock A/B Test (upper bound on savings, no smart gating)

**Goal:** Measure what would happen if we could *perfectly* gate the clock. This is a "ceiling test" — it tells us the best-case savings achievable by any phase-aware strategy. If even the dumbest always-low strategy doesn't save meaningful energy, no smart strategy will.

### 5.1 Protocol

For a subset of the sweep (pick the 2 workloads with the highest `gap_energy_frac` from Phase 3, at concurrency = 4 and 8; that's **2 × 2 = 4 workload/concurrency combos**), run 3 trials under each of:

| Mode | Command |
|---|---|
| `default` | `nvidia-smi -rgc` (autoboost, the normal baseline) |
| `lock_low` | `nvidia-smi -lgc ${FLOOR_CLK},${FLOOR_CLK}` (never upclock — worst case for latency, best for energy) |
| `lock_high` | `nvidia-smi -lgc ${MAX_CLK},${MAX_CLK}` (always upclock — worst case for energy) |
| `power_cap_low` | `nvidia-smi -pl 100` (soft cap at 100W per GPU) |
| `power_cap_mid` | `nvidia-smi -pl 150` |

Total: 4 combos × 5 modes × 3 trials = **60 runs**. Wall-time ~1.5 hours.

### 5.2 Metrics

Per (workload, concurrency, mode):
- `duration_s_median`
- `total_energy_J_median` (CPU RAPL + 4× GPU)
- `llm_avg_duration_s` (latency impact)
- `wall_time_regression_vs_default_pct`
- `energy_savings_vs_default_pct`

### 5.3 Pass criteria

H1 confirmed on the latency-vs-energy leg if:

- `lock_low` mode shows `energy_savings ≥ 10%` AND `wall_time_regression ≤ 20%` for at least one workload. (That's the worst-case floor. A smart per-phase gater should do strictly better.)

H0 confirmed if:

- `lock_low` blows up wall-time (> 50% regression) for all workloads, AND
- `lock_high` shows no meaningful energy increase over default (meaning autoboost is already giving you the equivalent of `lock_high` — the GPU is always at max).

The `lock_low` regression tells us how fast the GPU clock-ramp must be for a phase-aware gater to beat it. If the clock takes 500ms to ramp and LLM calls are 1s long, we've already lost the game.

---

## 6. Phase 5 — TP > 1 Validation (Llama-3.1-8B on all 4 GPUs)

**Goal:** Confirm the picture holds when GPUs are actually loaded with a real model. TinyLlama on tp=1 leaves 3 GPUs idle at floor, which inflates `gpu_idle_pct` artificially.

### 6.1 Protocol

Run a compact subset: 3 workloads (A1, A2, A4 — the range-spanning ones) × 2 concurrencies (4, 16) × 3 trials = **18 runs** with `Llama-3.1-8B` on tp=4.

Same instrumentation as Phase 3.

### 6.2 Pass criteria

- `gap_energy_frac` under Llama-3.1-8B + tp=4 is within 50% of the TinyLlama+tp=1 value. If it's dramatically smaller (say, <3%), the moat is an artifact of underutilizing GPUs with a small model, and the thesis needs re-scoping to "small-model agent deployments on larger clusters."

---

## 7. Phase 6 — Distributional and Tail-Latency Characterization

**Goal:** Two things V3 hid but that any reviewer will ask about.

### 7.1 Gap-duration distribution

From Phase 3 data, produce for each (workload, concurrency):
- Histogram of inter-request gap durations in ms, log-scale X axis
- P50, P90, P99 of gap duration
- Fraction of gaps < 50ms (below clock-ramp latency; unusable)
- Fraction of gaps > 500ms (plenty of room to park and ramp)

If 80%+ of gaps are sub-50ms, no clock-gating strategy is viable regardless of the average. This is a distributional kill criterion.

### 7.2 Per-GPU power imbalance

For tp=1 runs, confirm GPU 0 does all the work and GPUs 1–3 are at floor. If GPUs 1–3 are *not* at floor, investigate why — they should be, and if they aren't, there's an easy win on idle-GPU clock parking for multi-tenant hosts.

---

## 8. Deliverables and Decision Gate

### 8.1 Files

```
analysis/results_v4/
├── summary_table.csv             # one row per run from Phase 3 + 4 + 5
├── floor_characterization.csv    # Phase 1 results
├── rampup_characterization.csv   # Phase 2 results
├── clock_lock_ab.csv             # Phase 4 results
├── gap_distribution/             # per-run histograms
│   ├── A1_c8_t1.png
│   └── ...
├── plots/
│   ├── gap_energy_frac_by_workload_concurrency.png
│   ├── power_vs_clock_floor.png
│   ├── ramp_latency_histogram.png
│   ├── clock_lock_pareto.png      # energy vs wall-time under each lock mode
│   └── phase_power_breakdown.png   # stacked bar: LLM-busy / tool-busy / gap
└── v4_report.md                   # verdict
```

### 8.2 Decision criteria (read in order; first hit wins)

1. **Phase 1 floor-to-ceiling delta < 20W per GPU** → stop. No hardware lever. Pivot to a different moat (memory bandwidth gating, or pure orchestration latency optimization, or multi-tenant scheduling).
2. **Phase 2 clock-ramp > 100ms** → stop. GPU can't react fast enough. Pivot to "always low" power-cap work instead, which is a weaker but real moat.
3. **Phase 3 `gap_energy_frac < 5%` on all workloads** → stop. The gaps aren't energetically significant. Pivot to CPU-orchestration-latency work, or investigate server-side batching.
4. **Phase 4 `lock_low` regression > 50% wall-time on all workloads** → stop. Any gating would have to be near-perfect to beat the baseline, which is impractical. Pivot.
5. **Phase 3 `gap_energy_frac ≥ 15%` AND Phase 2 ramp < 100ms AND Phase 4 `lock_low` energy savings ≥ 10% at ≤ 20% wall-time cost** → **moat confirmed**. Proceed to V5, where we build the phase-aware gater.
6. **Intermediate outcomes (5–15% gap energy)** → narrow moat. Document honestly, ship a paper rather than a product, or specialize on the one workload where it's largest.

### 8.3 What V5 would look like (only if V4 confirms)

A V5 plan would build `optimizations/gpu_phase_gater.py` — a context manager wrapping each LLM call with `nvml.SetGpuLockedClocks(max, max)` on entry and `nvml.ResetGpuLockedClocks()` on exit — with feedback control on the measured ramp latency. We don't write a line of it until V4 lands a verdict.

---

## 9. Execution Order and Cost Estimate

| Phase | Runs | Wall-time | Human time |
|---|---|---|---|
| Instrumentation fixes (§1) | — | — | 2–4 hours |
| Add concurrency to A2–A5 | — | — | 2 hours |
| Phase 1 — floor | 4 GPUs × 7 clocks × 60s = ~30 min | 30 min | trivial |
| Phase 2 — ramp | ~100 requests | 20 min | 1 hour for analysis |
| Phase 3 — full sweep | 75 runs | ~2 hours | ~4 hours for analysis + plots |
| Phase 4 — clock-lock A/B | 60 runs | ~1.5 hours | 2 hours for analysis |
| Phase 5 — TP=4 | 18 runs | ~1 hour (Llama is slower) | 1 hour |
| Phase 6 — distribution | analysis only | — | 2 hours |
| **Total** | ~150 runs | ~5 hours GPU | ~15 hours human |

This is affordable in a single remote session with tmux.

---

## 10. What This Plan Explicitly Does Not Do

- Does not build any optimization (that's V5, conditional on outcome).
- Does not re-test the V3 CPU C-state optimizations. They failed because the CPU side is saturated at baseline; re-running won't change that.
- Does not presume the moat is GPU-side. The pass criteria can kill the hypothesis, in which case §8.2 lists the pivot targets.
- Does not assume CloudLab V100 hardware behaves like datasheet V100. Phase 1 establishes actual floor, not a guessed one.

---

*End of V4 instructions. All experiments are falsifiable, and the decision gate in §8.2 forces an honest answer before we invest engineering effort in a V5 optimization.*
