# Project Progress & Artifact Locations

This document is a **single handoff** for everything completed so far: workloads, experiments, where files live locally and on the remote CloudLab node, and how to reproduce or extend the work.

**Last updated:** 2026-04-19  
**Local workspace:** `c:\Users\Prodyut\Downloads\cstates_master\`  
**Remote node:** `sorendu@c4130-110133.wisc.cloudlab.us` (Wisconsin CloudLab)

---

## 1. What we set out to do

- Compare **CPU C-state behavior** (especially **C6 on vs off**) across **ML workloads** that stress the Linux `menu` cpuidle governor differently (bursty vs regular idle).
- Run experiments on a **GPU node** (4× V100) with **RAPL** (CPU package power), **`nvidia-smi`** (GPU util / power / clocks / memory), **`cpufreq`** (per-core frequency), and **C-state residency** snapshots.
- **Document results** locally: tables, plots, and raw traces.

---

## 2. Workloads (repo / experiment IDs)

| ID | Workload | Script / entrypoint (remote repo) | What it does |
|----|----------|-----------------------------------|----------------|
| **E7** | RL training | `18742_Profiler/workload/rl_train.py` | GRPO on TinyLlama-1.1B (TRL `GRPOTrainer`), bursty phases |
| **E8** | GAN training | `18742_Profiler/workload/gan_train.py` | WGAN-GP on CIFAR-10, 5:1 D:G asymmetry |
| **E10** | GNN training | `18742_Profiler/18742_Profiler/gnn_train.py` | GraphSAGE on ogbn-products, irregular sampling |
| **E5** | vLLM inference | `vllm.entrypoints.openai.api_server` + `workload/vllm_load_generator.py` | TinyLlama served, Poisson client load |

**Upstream repo (cloned on remote):** `~/18742_Profiler/` — paths in run commands are relative to `workload/` or nested `18742_Profiler/` for `gnn_train.py`.

---

## 3. What has been completed (by workload)

### RL (E7)

- **Design:** Original plan included a **2×2** matrix (placement × C6); the completed RL campaign used **default placement + pinned** variants in some runs; the **primary documented default-vs-C6** comparison uses **R00 (C6 off)** vs **R01 (C6 on)** style naming.
- **Runs:** Multiple trials under `rl_2x2_*` experiment directory on remote; **3 trials** per cell for the default+C6 slice.
- **Local artifacts:**
  - **Full tarball:** `experiments/rl/rl_2x2_results.tar.gz` — contains per-run `gpu_trace.csv`, `rapl_trace.txt`, `run_summary.json`, `cstate_delta.json`, logs, etc.
  - **Traces used in tables/plots:** `raw_traces/rl/` — `R00_*` / `R01_*` for RAPL, CPU freq, GPU (from the dedicated power+freq monitor run aligned with C6-off vs C6-on).
- **Reports:** `experiments/rl/RL_2x2_EXPERIMENT_RESULTS.md` (if present), metrics in `latest_4_workloads.md`.
- **Plots:** `plots/rl/` — GPU frequency/util, CPU power/freq, heatmaps.

### GAN (E8)

- **Design:** **C6 off vs C6 on**, **3 trials each**, **no pinning** (per user request for the “other 3 workloads” batch).
- **Parameters (shortened run):** 300 generator iterations, `n_critic=5`, batch 64 (see remote `run_3workloads_experiment.sh`).
- **Local traces:** `raw_traces/GAN_c6off_trial{1,2,3}/`, `GAN_c6on_trial{1,2,3}/` — each folder has `rapl_trace.txt`, `cpu_freq_trace.txt`, `gpu_trace.csv`, `cstate_pre.json`, `cstate_post.json`, `run_summary.json`.

### GNN (E10)

- **Design:** Same C6 matrix, 3 trials; shortened: **2 epochs**, **100 steps/epoch**, batch 1024, neighbor fan-out 15-10-5.
- **Local traces:** `raw_traces/GNN_c6off_trial{1,2,3}/`, `GNN_c6on_trial{1,2,3}/`.
- **Caveat:** **Trial 1 C6-off** is ~30s slower due to **cold NFS/page-cache** on first dataset touch; variance in the summary table is dominated by this, not C6 physics alone. See discussion in `ALL_WORKLOADS_RESULTS.md` / analysis notes.

### vLLM (E5)

- **Design:** TinyLlama, **tensor parallel 4**, client **rate = 3 req/s**, **90s** per run, 3 trials × 2 configs.
- **Environment:** `vllm_venv_v2` under `/proj/cpu-utilization-PG0/`; **vLLM 0.19.0** required **`python3.12-dev`** on the node for JIT/CUDA helper compilation; server flag **`--no-enable-log-requests`** (not `--disable-log-requests`).
- **Local traces:** `raw_traces/VLLM_c6off_trial{1,2,3}/`, `VLLM_c6on_trial{1,2,3}/` — includes `vllm_results.jsonl` from the load generator.
- **Note:** An earlier batch failed server startup due to wrong CLI flag + missing headers; a **rerun** after fixes produced valid traces.

---

## 4. Where everything lives on this PC (local tree)

```
cstates_master/
├── README.md                          # Short repo guide + directory map
├── experiments/
│   ├── PROJECT_PROGRESS.md             # ← this file (full progress + locations)
│   ├── latest_4_workloads.md           # All metrics tables (4 workloads × C6 off/on)
│   ├── ALL_WORKLOADS_RESULTS.md      # Narrative findings + interpretation
│   └── rl/
│       └── rl_2x2_results.tar.gz       # Full RL 2×2 experiment archive from remote
├── raw_traces/                         # Downloaded traces used for plots & tables
│   ├── 3wl_traces_only.tar.gz          # GAN/GNN/VLLM bundle (optional; may be extracted)
│   ├── rl/                             # R00/R01 RAPL, CPU freq, GPU (power-monitor run)
│   ├── GAN_c6off_trial1 … GAN_c6on_trial3
│   ├── GNN_c6off_trial1 … GNN_c6on_trial3
│   ├── VLLM_c6off_trial1 … VLLM_c6on_trial3
│   └── vllm_traces.tar.gz              # Optional archive of vLLM-only pull
├── plots/
│   ├── rl/                             # RL figures
│   ├── gan/                            # gpu_metrics, cpu_power, cpu_freq, heatmap
│   ├── gnn/
│   ├── vllm/
│   └── perf_cstate_summary.json        # Machine-readable summary from plot_all_workloads.py
├── scripts/
│   ├── remote/                         # Bash for CloudLab (setup, run RL 2×2, run 3 workloads, vLLM fix)
│   └── analysis/                     # plot_all_workloads.py, full_metrics_table.py, plot_cpu_power_freq_rl.py, …
└── docs/                               # Experiment plans, handoffs, memcached notes, etc.
```

**Other local folders** (not all workload-specific):

- `downloaded_results_remote/` — additional pulls from remote experiments (e.g. non-ML / other dates).
- `pradyut_bundle/` — bundled workload copies / scripts (may overlap with `18742_Profiler` layout).
- `results/`, `scripts/` (root-level) — assorted helpers (`gpu_sampler.py`, `cstate_monitor.py`, etc.).

---

## 5. Where everything lives on CloudLab (remote)

| Purpose | Path |
|--------|------|
| Project scratch (large venvs, datasets, experiment outputs) | `/proj/cpu-utilization-PG0/` |
| RL virtualenv | `/proj/cpu-utilization-PG0/rl_venv` |
| GNN venv (rebuilt for py3.12) | `/proj/cpu-utilization-PG0/gnn_venv_v2` |
| vLLM venv | `/proj/cpu-utilization-PG0/vllm_venv_v2` |
| GAN runs used **`rl_venv`** (torch + torchvision already present) | same `rl_venv` |
| ogbn-products dataset | `/proj/cpu-utilization-PG0/datasets/ogbn_products/` |
| Example RL 2×2 experiment dir | `/proj/cpu-utilization-PG0/exp/rl_2x2_20260416_223938/` |
| Example 3-workload batch | `/proj/cpu-utilization-PG0/exp/3workloads_20260416_235838/` |
| vLLM C-state rerun | `/proj/cpu-utilization-PG0/exp/vllm_cstate_20260417_012611/` |
| Cloned profiler repo | `/users/sorendu/18742_Profiler/` |

Scripts copied to the remote home for execution include e.g. `~/setup_gnn_vllm_venvs.sh`, `~/run_3workloads_experiment.sh`, `~/run_vllm_experiment.sh` (exact names may vary; authoritative copies are under **`scripts/remote/`** in this repo).

---

## 6. Metrics captured per run (when instrumentation succeeded)

| Artifact | Content |
|----------|---------|
| `gpu_trace.csv` | `nvidia-smi` query every **250 ms**: per-GPU util %, power W, SM MHz, memory MiB |
| `rapl_trace.txt` | Intel RAPL **energy_uj** per package, **sudo** read, ~250 ms |
| `cpu_freq_trace.txt` | `scaling_cur_freq` for **all 32** logical CPUs, ~250 ms |
| `cstate_pre.json` / `cstate_post.json` | Full cpuidle state **time_us** counters (used to derive residency %) |
| `run_summary.json` | Wall-clock seconds (and workload tag) where applicable |
| RL tarball also | `cstate_delta.json` — pre-computed **state_pct** |

---

## 7. Scripts worth knowing

| Local path | Role |
|------------|------|
| `scripts/analysis/plot_all_workloads.py` | Regenerate **GAN/GNN/VLLM** (+ RL if traces present) comparison plots |
| `scripts/analysis/full_metrics_table.py` | Print **full numeric tables** (stdout); logic for RL tarball + `raw_traces/rl` |
| `scripts/remote/run_3workloads_experiment.sh` | Orchestrate GAN + GNN + vLLM (C6 off/on, 3 trials) |
| `scripts/remote/run_vllm_experiment.sh` | vLLM-only C6 experiment with fixed vLLM 0.19 flags |
| `scripts/remote/setup_gnn_vllm_venvs.sh` | Install **gnn_venv_v2** + **vllm_venv_v2** |
| `scripts/remote/run_rl_2x2_experiments.sh` | Original RL 2×2 matrix driver |

---

## 8. High-level results (one glance)

| Workload | C6-on vs C6-off (wall time) | Qualitative |
|----------|-----------------------------|-------------|
| RL | ~**+1.5%** faster with C6 on | CPU power down; GPU clocks up |
| GAN | ~**−9.7%** slower with C6 on | Short idle periods → wakeup tax |
| GNN | ~**+2.5%** faster (inflated variance on C6-off trial 1) | Longer idles; cache caveat |
| vLLM | ~**+0.4%** wall time; **~−18% mean request latency** with C6 on | GPU-heavy; CPU sleeps between requests |

Full tables: **`experiments/latest_4_workloads.md`**. Narrative: **`experiments/ALL_WORKLOADS_RESULTS.md`**.

---

## 9. Non-ML workloads (Memcached, Redis, DLRM, …)

**`PROJECT_PROGRESS` sections 1–8 and `latest_4_workloads.md` do *not* include full metric tables for Memcached** — those experiments are a **separate track** (CPU/network-focused, different machine runs and dates). They are documented elsewhere in this repo.

| What | Where |
|------|--------|
| **Runbook** — W1 Memcached, W2 Redis, pinning, memtier, result paths | `docs/EXPERIMENT_INSTRUCTIONS_NON_ML_WORKLOADS.md` |
| **Follow-up plan** — idle histograms, oracle-gap proxy, per-core C6 | `docs/EXPERIMENT_NEXT_DATA_REASON_FOR_MEMCACHED.md` |
| **Analysis report (2026-04-16)** — Memcached vs Redis vs DLRM idle stats, sweep, TEO vs menu | `docs/EXPERIMENT_NEXT_REPORT_2026-04-16_REASON_FOR_MEMCACHED.md` |
| **Broader non-ML batch** — ops/s, p99, C6%, service conflicts note | `docs/EXPERIMENT_REPORT_2026-04-16_NONML+2CONTRIBUTIONS.md` |
| **Downloaded artifacts** — JSON/CSV (e.g. `memcached_oracle_gap.json`, `idle_hist_memcached_c6on.csv`, IRQ steering, Redis/DLRM peers) | `downloaded_results_remote/results_2026-04-16/e_next/` |

**One-line takeaway (from those docs):** on the hardware analyzed there, **Memcached** spends most idle time in **very short** gaps, so **C6 event fraction stays low** even when C6 is enabled; **Redis** shows more C6 than Memcached; **DLRM** (GPU-bound) shows long idle windows and high C6 — the “idle window shape” story. Numbers and tables are in the linked markdown files and under `e_next/`.

---

## 10. Not done / out of scope (ML track)

- Systematic **DLRM**, **Whisper**, **YOLO** in the **same** 4-workload GPU matrix as §3 (non-ML work has partial coverage under `docs/` + `downloaded_results_remote/` instead).
- **Pinned vs default** CPU placement for GAN/GNN/vLLM (explicitly skipped per user request for the “other 3 workloads” batch).
- **Fresh re-run** of GNN with explicit **cache warm-up** or **trial order randomization** (recommended for publication-quality GNN numbers).

---

## 11. How to regenerate tables and plots locally

```powershell
cd c:\Users\Prodyut\Downloads\cstates_master

# Full text tables (console)
python scripts\analysis\full_metrics_table.py

# Plots + JSON summary (expects flat layout under raw_traces\ with GAN_*, GNN_*, VLLM_*)
python scripts\analysis\plot_all_workloads.py --results_dir raw_traces --plots_base plots
```

Ensure `raw_traces\rl\` contains `R00_*` / `R01_*` files and `experiments\rl\rl_2x2_results.tar.gz` exists for RL rows in `full_metrics_table.py`.

---

## 12. Document index

| File | Purpose |
|------|---------|
| `experiments/PROJECT_PROGRESS.md` | **This file** — progress + locations |
| `experiments/latest_4_workloads.md` | **Metric tables** (4 ML workloads, C6 off/on only) |
| `experiments/ALL_WORKLOADS_RESULTS.md` | Interpretation + thesis hooks (ML batch) |
| `README.md` | Short directory map + workload IDs |
| `docs/EXPERIMENT_INSTRUCTIONS_NON_ML_WORKLOADS.md` | Memcached / Redis / non-ML runbooks |
| `docs/EXPERIMENT_NEXT_*_MEMCACHED*.md` | Memcached follow-up analysis & plans |
| `downloaded_results_remote/results_2026-04-16/e_next/` | Non-ML experiment outputs (JSON, CSV) |

---

*End of handoff.*
