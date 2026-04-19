# C-States Profiler — Experiment Results

This repo contains experiment results and analysis scripts comparing CPU C-state availability
(C6 Off vs C6 On) across ML workloads running on CloudLab V100 nodes.

**Full progress handoff (workloads, remote paths, local artifacts):** [`experiments/PROJECT_PROGRESS.md`](experiments/PROJECT_PROGRESS.md)

## Directory Structure

```
cstates_master/
├── experiments/          # Raw remote result tarballs and reports per workload
│   ├── rl/               # RL (GRPO/TinyLlama) 2x2 results
│   ├── gan/              # GAN (WGAN-GP / CIFAR-10) C6-off vs C6-on
│   ├── gnn/              # GNN (GraphSAGE / ogbn-products) results
│   └── vllm/             # vLLM inference (TinyLlama, Poisson load) results
│
├── plots/                # All generated figures, organized by workload
│   ├── rl/
│   ├── gan/
│   ├── gnn/
│   └── vllm/
│
├── raw_traces/           # Downloaded raw monitor traces (RAPL, CPU freq, GPU CSV)
│   ├── rl/
│   ├── gan/
│   ├── gnn/
│   └── vllm/
│
├── scripts/
│   ├── remote/           # Shell scripts run on the CloudLab SSH node
│   └── analysis/         # Local Python plotting/analysis scripts
│
└── docs/                 # Experiment plans and notes
```

## Workloads

| ID | Workload | Model/Dataset | Key characteristic |
|----|----------|---------------|-------------------|
| E7 | RL training | GRPO / TinyLlama-1.1B | Bursty generation + reward phases |
| E8 | GAN training | WGAN-GP / CIFAR-10 | 5:1 discriminator/generator asymmetry |
| E10 | GNN training | GraphSAGE / ogbn-products | Power-law subgraph sampling irregularity |
| E5 | vLLM inference | TinyLlama + Poisson arrivals | Mixed idle/active from request gaps |

## Experiment Design

- **Matrix**: C6-off vs C6-on × 3 trials each (no CPU pinning variation)
- **Remote**: `sorendu@c4130-110133.wisc.cloudlab.us`  (4× V100 SXM2-16GB, 2× Xeon E5-2667 v4)
- **Metrics collected per run**:
  - `gpu_trace.csv` — `nvidia-smi` at 250ms: util, power, SM freq, memory
  - `rapl_trace.txt` — RAPL `energy_uj` at 250ms (sudo): per-socket power
  - `cpu_freq_trace.txt` — `scaling_cur_freq` at 250ms: all 32 logical CPUs
  - `cstate_pre.json` / `cstate_post.json` — C-state residency snapshots

## Key Plots

Each workload directory under `plots/` contains:
- `gpu_metrics_c6off_vs_c6on.png` — GPU util, total power, SM freq
- `cpu_power_c6off_vs_c6on.png` — RAPL package power (total + per socket)
- `cpu_freq_c6off_vs_c6on.png` — CPU frequency over time (all CPUs, per socket)
- `cpu_freq_heatmap_c6off_vs_c6on.png` — Per-CPU frequency heatmap

## Running Analysis

```bash
# After downloading results from remote:
python scripts/analysis/plot_all_workloads.py \
    --results_dir raw_traces/<workload>/<experiment_dir> \
    --plots_base plots/
```

## Remote Scripts

| Script | Purpose |
|--------|---------|
| `scripts/remote/setup_gnn_vllm_venvs.sh` | Create Python 3.12 venvs for GNN + vLLM |
| `scripts/remote/run_3workloads_experiment.sh` | Run GAN+GNN+vLLM experiments (C6 on/off, 3 trials) |
| `scripts/remote/run_power_freq_monitor_rl.sh` | RL power+freq monitoring run |
| `scripts/remote/run_rl_2x2_experiments.sh` | Original RL 2x2 experiment |
