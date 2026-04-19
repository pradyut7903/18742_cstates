# Next Data to Collect — Follow-up Experiments & Analysis

**Purpose:** This document tells agents what to run or compute next, after `EXPERIMENT_REPORT_2026-04-16.md`.  
**Host:** `ssh sorendu@<cloudlab-node>.wisc.cloudlab.us` (replace with current reservation)  
**Results root:** `/users/sorendu/pradyut/experiments/results`  
**Profiler:** `/users/sorendu/pradyut/profiling_toolkit/profile_orchestrator.py` (same flags as prior runs)

---

## 0. Prerequisites (run once per session)

```bash
export PRADYUT="/users/sorendu/pradyut"
export TOOLKIT="$PRADYUT/profiling_toolkit"
export RESULTS="$PRADYUT/experiments/results"
export PATH=/usr/local/cuda-12.4/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:$LD_LIBRARY_PATH

df -h /
mkdir -p "$RESULTS/e_next"
```

---

# TIER A — Analysis only (no new hardware experiments)

These use **existing** result directories from the 2026-04-16 batch. Produce CSV/JSON + a short `e_next/analysis/README.md` summary.

## A1. Idle distribution: Memcached vs Redis vs DLRM (C6-on)

**Hypothesis:** Memcached’s ~2.8% C6 vs Redis’s ~31.5% vs DLRM’s ~96% correlates with idle duration mass below C6 target residency (276 µs on this hardware).

**Inputs:** Paths from the report (adjust if folder names differ):

- `.../e_memcached/c6on/idle_events.csv`
- `.../e_redis/c6on/idle_events.csv`
- `.../e_pstate_dlrm/default_c6on/idle_events.csv` (or `e_dlrm_batch1/c6on` if that is the canonical DLRM run)

**Deliverables:**

1. `e_next/analysis/idle_hist_memcached_c6on.csv` — histogram bins (µs): count, fraction
2. Same for Redis and DLRM
3. `e_next/analysis/idle_compare_summary.json` with fields per workload:
   - `pct_lt_276us`, `pct_276_4000us`, `pct_gt_4000us` (4 ms tick bucket)
   - `median_us`, `p90_us`, `p99_us`
   - `c6_event_pct` (fraction of `idle_complete` rows where `state_name==C6`)
   - `c1e_event_pct`, `c1_event_pct`, `poll_event_pct`

**Agent script spec (Python):** Read `idle_events.csv`, filter `event==idle_complete` (if column exists; else all rows), use `duration_us`, ignore non-positive durations.

**Success criteria:** Memcached shows a much larger fraction of idles `<276µs` than DLRM; Redis in between.

---

## A2. “Oracle gap” proxy on Memcached C6-on (same trace)

**Hypothesis:** Many idles are long enough for C6 but the governor stayed shallow (C1E/C1), matching menu’s blind spot around network-driven wakeups.

**Method (conservative oracle):**

- For each `idle_complete` row with `duration_us = d` and `state_name = s`:
  - If `d >= 600` µs → oracle says “C6 was justified” (same break-even used in GAME_PLAN).
  - If `d < 276` µs → oracle says “shallow only”.
  - Between 276–600 µs → label `ambiguous`.

**Metrics:**

- `shallow_miss_rate` = fraction of events where `d >= 600` AND `s != C6` (e.g. C1E/C1)
- `deep_mistake_rate` = fraction where `d < 276` AND `s == C6`

**Deliverable:** `e_next/analysis/memcached_oracle_gap.json`

**Success criteria:** Non-trivial `shallow_miss_rate` on Memcached C6-on; DLRM should have near-zero `shallow_miss_rate`.

---

## A3. System EDP table for **all** completed workloads (C6 off vs on)

**Hypothesis:** One figure/table “C6 helps everywhere; governor C6 utilization varies” strengthens the paper.

**For each run pair** (`c6off` / `c6on` or equivalent):

- Mean CPU W from `rapl_trace.csv` (sum both packages if two columns)
- Mean GPU W from `gpu_trace.csv` (0 for CPU-only workloads)
- `train_duration_s` from `run_metadata.json`
- `Sys_EDP = (CPU_W + GPU_W) * T^2` **or** `(CPU_W+GPU_W)*T` if your project standardized on linear energy — **pick one formula and use it consistently**; document in JSON.

**Workload-specific perf** (read from logs / summary json):

- Memcached/Redis: ops/s, p99 ms from memtier output in `training_output.log`
- DLRM: QPS from `dlrm_summary.json`
- RL: wall time only (or steps/s if logged)
- Whisper/YOLO/Augment: as in prior report

**Deliverable:** `e_next/analysis/unified_edp_table.csv` + `unified_edp_table.json`

---

## A4. Per-core C6 fraction (Memcached C6-on)

**Hypothesis:** A few “hot” cores service IRQs and never reach C6; others idle long. This explains low global C6% without invoking package C6.

**Method:** From `idle_events.csv`, group by `cpu`, compute fraction of events where `state_name==C6` per CPU.

**Deliverable:** `e_next/analysis/memcached_per_core_c6.csv`

**Success criteria:** Strong skew — e.g. CPUs 0–3 low C6%, rest higher.

---

# TIER B — New measurements (same machine class)

## B1. Fix turbostat capture for **Pkg%pc6** (package C-state)

**Problem:** Prior consolidation logs often only had `PkgWatt`, not `Pkg%pc6`.

**Steps:**

1. Run `sudo turbostat -h` and confirm which columns exist on this kernel/CPU.
2. If `Pkg%pc6` exists, use an explicit column list that **includes** it, e.g.:

```bash
sudo turbostat --show Package,Core,CPU,Busy%,Bzy_MHz,PkgWatt,Pkg%pc2,Pkg%pc3,Pkg%pc6,Pkg%pc7 \
  --interval 1 --num_iterations 180 2>&1 | tee "$RESULTS/e_next/turbostat_probe.txt"
```

3. If `Pkg%pc6` does **not** exist, document in `e_next/turbostat_probe.txt` and fall back to:
   - `intel-rapl` energy counters (already have RAPL), **plus**
   - MSR / `perf` (optional) — only if course policy allows; otherwise skip.

**Re-run (short) two profiled workloads** with parallel turbostat (same as instructions doc):

- DLRM `consolidated_2core` (120 s)
- RL `consolidated_4core` (120 s or full RL short steps)

**Deliverable:** `e_next/pkgc6_redo/*/turbostat.log` + profiler output dirs.

**Success criteria:** At least one log file contains parseable `Pkg%pc6` columns for both sockets (or per-package rows).

---

## B2. Memcached sweep: load vs C6% vs tail latency

**Hypothesis:** At **lower** offered load, idle intervals lengthen → C6% should rise; at **higher** load, C6% stays crushed and tail latency may diverge more between C6 on/off.

**Setup:** Same memcached + memtier pattern as W1, but sweep **clients** or **threads** (pick one knob):

| Run ID | memtier `--clients` | `--threads` | C6 | Duration |
|--------|---------------------|-------------|-----|----------|
| `mc_sweep_c01` | 10 | 4 | on | 120s |
| `mc_sweep_c02` | 25 | 4 | on | 120s |
| `mc_sweep_c03` | 50 | 8 | on | 120s |
| `mc_sweep_c04` | 100 | 8 | on | 120s |

Repeat the **most interesting** point (likely `clients=50`) with **C6 off** for contrast.

**Profiler `--cmd`:** the `memtier_benchmark ... --test-time=120` command only (server started before profiler).

**Deliverables per run:** standard profiler folder + extract ops/s, p50/p99/p999 from `training_output.log`.

**Success criteria:** Monotone story or clear knee: C6% vs load; tail latency vs load.

---

## B3. Redis sweep (mirror B2)

Same structure; Redis often showed more C6 than Memcached — use sweep to see **where** Redis transitions toward “GPU-like” idle regularity.

---

## B4. `cpuidle` governor A/B: `menu` vs `teo` (if `teo` is available)

**Hypothesis:** TEO changes shallow/deep mix on bursty idles; effect may appear on Redis/Memcached more than DLRM.

**Check:**

```bash
cat /sys/devices/system/cpu/cpuidle/current_driver
ls /sys/devices/system/cpu/cpu0/cpuidle | head
cat /sys/devices/system/cpu/cpu0/cpuidle/state0/disable  # sanity

# See available governors
cat /sys/devices/system/cpu/cpu0/cpuidle/available_governors 2>/dev/null || \
  grep . /sys/devices/system/cpu/cpu*/cpuidle/governor_ro 2>/dev/null
```

**If `teo` is listed:**

```bash
echo teo | sudo tee /sys/devices/system/cpu/cpu*/cpuidle/governor
```

Run **one short** standardized workload each (120s):

- Redis at `clients=50, threads=8`
- Memcached at `clients=50, threads=8`

Then restore:

```bash
echo menu | sudo tee /sys/devices/system/cpu/cpu*/cpuidle/governor
```

**Deliverable:** `e_next/teo_vs_menu/{redis,memcached}/{menu,teo}/` full profiler trees.

**Success criteria:** Any measurable difference in C6%, p99 latency, or ops/s between governors on **network** workloads counts as a win for the narrative.

**If `teo` is not available:** Record kernel config `grep CONFIG_CPU_IDLE_GOV_TEO /boot/config-$(uname -r)` and skip.

---

## B5. Interrupt budget experiment (Memcached) — controlled IRQ affinity

**Hypothesis:** Steering IRQs to 1–2 cores raises C6% on **other** cores (even if global C6% is similar, per-core A4 should change shape).

**Protocol:**

1. Stop `irqbalance`; set smp_affinity for IRQs to mask `0x3` (CPUs 0–1) as in consolidation doc.
2. Run memtier pinned to CPUs 2–5: `taskset -c 2-5 memtier_benchmark ...`
3. Profile 120s, C6 on.
4. Control: same memtier but **no** IRQ steering, irqbalance on.

**Deliverables:** two profiler dirs + A4-style per-core CSV for each.

**Success criteria:** “IRQ cores” low C6, “client cores” higher C6; global ops/s within noise OR improved p99.

---

## B6. DLRM: repeat “medium stress” with more points (explain the anomaly)

**Hypothesis:** The medium-stress throughput bump is real and has a sweet spot in background CPU intensity.

**Sweep** `stress-ng --cpu N` with `N ∈ {0,2,4,6,8}` on **socket-1 only** (`taskset` on stress), DLRM pinned to socket-0 (same as prior W6 intent). Fixed `num_queries` so wall time comparable.

**Metrics:** QPS, Sys EDP, C6%, mean CPU W pkg0 vs pkg1 (from RAPL columns if separate).

**Deliverable:** `e_next/dlrm_stress_sweep/summary.csv`

**Success criteria:** Non-monotonic curve with an interior optimum; if flat, document null result.

---

## B7. Optional: `nohz_full` spot-check (one workload, short)

**Only if** reboot + GRUB change is acceptable for the project timeline.

**Hypothesis:** With tickless idle on worker cores, idle histograms shift; Memcached might **increase** C6% or expose shorter idles more clearly.

**Minimal experiment:**

- Enable `nohz_full` on socket-0 HT pairs used for Memcached server + client.
- Repeat **one** Memcached run (same as B2 mid load), 120s, C6 on.
- Save `/proc/cmdline` copy in results.

**Deliverable:** `e_next/nohz_memcached/` + histogram A1-style.

**Abort if:** no team approval for reboot.

---

# TIER C — Artifact bundle for the report

## C1. Single “master figure” data file

Combine A3 + key columns from A1/A2 into:

`e_next/analysis/master_figure_data.json`

Schema suggestion:

```json
{
  "workloads": [
    {
      "name": "memcached",
      "c6_on_residency_pct": null,
      "idle_hist_bins_url": "analysis/idle_hist_memcached_c6on.csv",
      "shallow_miss_rate": null,
      "edp_off": null,
      "edp_on": null,
      "perf_delta_pct": null
    }
  ]
}
```

Agents should fill numbers from measured outputs.

---

## C2. Reproducibility snapshot

After any new runs:

```bash
uname -a > "$RESULTS/e_next/uname.txt"
cat /proc/cmdline > "$RESULTS/e_next/cmdline.txt"
sysctl kernel.sched_* 2>/dev/null | head -50 > "$RESULTS/e_next/sysctl_sched_sample.txt"
for g in /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor /sys/devices/system/cpu/cpu0/cpuidle/governor; do
  echo "### $g"; cat $g 2>/dev/null; done > "$RESULTS/e_next/governors.txt"
```

---

# Execution order (recommended for agents)

| Order | ID | Type | Est. effort |
|------:|----|------|-------------|
| 1 | A1–A4 | Analysis | Low (CPU only) |
| 2 | A3 | Analysis | Low |
| 3 | B1 | Short measurement | Low |
| 4 | B2–B3 | Sweeps | Medium |
| 5 | B4 | A/B if available | Low |
| 6 | B5 | IRQ experiment | Medium |
| 7 | B6 | Stress sweep | Medium |
| 8 | B7 | Optional reboot | High coordination |
| 9 | C1–C2 | Packaging | Low |

---

# Disk and safety

- Delete large ftrace artifacts after CSVs exist: `rm -f .../ftrace_trace.dat .../ftrace_report.txt`
- Always restore: C6 enabled (`state3/disable=0`), cpufreq governor `powersave` (or site default), `irqbalance` running, kill memcached/redis test instances.
- For Memcached/Redis: **stop system services** before experiment-managed servers to avoid port conflicts (as in 2026-04-16 recovery note).

---

# What “done” looks like for the course writeup

1. A **single figure**: workload vs (C6% when enabled) vs (% EDP reduction C6off→on), using A3.
2. A **Memcached-focused figure**: idle histogram + oracle shallow-miss rate (A1 + A2).
3. Optional **mechanism** figure: per-core C6 heatmap (A4) + IRQ steering before/after (B5).
4. If B1 succeeds: **one** plot of `Pkg%pc6` vs time for consolidated RL/DLRM.
5. If B4 succeeds: one table `menu` vs `teo` for Redis/Memcached.

---

*Document version: 2026-04-16 — for agent execution after `EXPERIMENT_REPORT_2026-04-16.md`.*
