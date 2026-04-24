# Agentic Workload Experiment Summary

## Scope

Completed inside `agentic_experiments`:

- Smoke test for all 5 workloads
- Primary 30-run matrix from `run_experiments.sh`
  - `A1`-`A5`
  - `c6off` and `c6on`
  - 3 trials each
- Scaling sweep from instructions section 16
  - `A1` and `A2`
  - batch sizes `1, 2, 4, 8, 16`
  - `c6on`
- Extra profiling from instructions sections 14 and 15
  - `perf stat` on `A2`
  - `turbostat` on `A1`

Raw data is under `agentic_experiments/traces/` and the aggregate CSV is `agentic_experiments/analysis/results/summary_table.csv`.

## Execution Notes

Several repo fixes were needed before the experiments would run correctly on `sorendu@c4130-110133.wisc.cloudlab.us`:

- `start_vllm.sh` used an outdated `vllm` flag. It was updated from `--disable-log-requests` to `--no-enable-log-requests`.
- `start_vllm.sh` hardcoded `MAX_MODEL_LEN=4096`; TinyLlama only supports `2048`, so that was corrected.
- `c6_disable.sh`, `c6_enable.sh`, and `check_cstates.py` assumed `state3 == C6`. On this Xeon host, `state3` is `C3` and `state4` is `C6`. The scripts were fixed to discover the `C6` state by name.
- `summarize_runs.py` was patched to tolerate sparse GPU traces.
- A header/query mismatch was found in `profiling/gpu_sampler.py`. The raw runs completed, but the GPU util/power columns in `summary_table.csv` should be treated as unreliable for this experiment set.

## Primary Matrix Results

Median wall-clock time by workload:


| Workload                    | `c6off` median (s) | `c6on` median (s) | Wall-time impact |
| --------------------------- | ------------------ | ----------------- | ---------------- |
| `A1` ReAct + HotpotQA       | 44.725             | 44.662            | -0.14%           |
| `A2` RAG Pipeline           | 20.277             | 20.453            | +0.87%           |
| `A3` LangChain QA           | 11.916             | 12.192            | +2.32%           |
| `A4` SWE-Agent-style coding | 36.867             | 39.698            | +7.68%           |
| `A5` Reflexion + MATH       | 24.293             | 24.569            | +1.14%           |


Observed C6 residency:

- `c6off` runs showed `0%` `C6` residency across the 30-run matrix.
- `c6on` runs showed very high `C6` residency, typically `99.45%` to `99.71%`.

Energy trends from valid RAPL aggregates:


| Workload | Avg energy `c6off` (J) | Avg energy `c6on` (J) | Delta   |
| -------- | ---------------------- | --------------------- | ------- |
| `A1`     | 3280.7                 | 3142.2                | -4.22%  |
| `A2`     | 1679.6                 | 1622.0                | -3.43%  |
| `A4`     | 3013.6                 | 2978.1                | -1.18%  |
| `A5`     | 2066.9                 | 1803.5                | -12.74% |


Notes:

- `A3` had a strong external-network outlier: `LangChain_QA_c6on_trial3` took `118.057s`, while the other five `A3` trials were about `11-12s`. Its workload summary shows `avg_search_s=7.3909`, so this looks like web-search latency variance rather than a pure C-state effect.
- `A4` had one corrupted RAPL aggregation: `SWEAgent_Coding_c6off_trial1` summed to a large negative value, so the energy comparison above excludes invalid negative totals.

## Workload Behavior

Aggregate workload-level behavior from the per-run `summary.json` files:

- `A1` averaged `5.8` LLM calls and `5.75` tool calls per task.
- `A2` spent only about `4.3%` of run time in retrieval on average, with `avg_generation_s ≈ 0.401s` per query.
- `A3` averaged `avg_search_s ≈ 1.395s`, `avg_generation_s ≈ 0.525s`, and `avg_cpu_pct ≈ 36.37%`, but that average includes the single search outlier.
- `A4` had a mean `pass_rate` of `0.117` and mean `avg_steps` of `4.53`.
- `A5` achieved mean `accuracy=0.977`, `avg_trials=1.34`, and `retry_rate=0.28`.

## Scaling Results

`A1` scaling under `c6on`:


| Batch | Duration (s) | Effective throughput (req/s) | Gain vs previous |
| ----- | ------------ | ---------------------------- | ---------------- |
| 1     | 10.416       | 0.480                        | -                |
| 2     | 23.586       | 0.424                        | 0.88x            |
| 4     | 44.771       | 0.447                        | 1.05x            |
| 8     | 44.681       | 0.895                        | 2.00x            |
| 16    | 44.541       | 1.796                        | 2.01x            |


`A2` scaling under `c6on`:


| Batch | Duration (s) | Effective throughput (req/s) | Gain vs previous |
| ----- | ------------ | ---------------------------- | ---------------- |
| 1     | 10.058       | 0.497                        | -                |
| 2     | 12.533       | 0.798                        | 1.61x            |
| 4     | 16.221       | 1.233                        | 1.55x            |
| 8     | 25.055       | 1.596                        | 1.29x            |
| 16    | 41.328       | 1.936                        | 1.21x            |


Interpretation:

- `A1` flattened in wall time once the task count reached about `20`, so higher offered load translated almost directly into better throughput at `8` and `16`.
- `A2` scaled sublinearly after batch `4`, which is consistent with CPU-side retrieval/orchestration pressure growing faster than throughput.

## Extra Profiling

`perf stat` on `A2` (`traces/extra_profiles/A2_perf/A2_perf_stat.txt`):

- IPC varied roughly from `0.43` to `1.33` across 1-second windows.
- LLC-load-miss rate ranged from about `4.33%` up to `61.31%`.
- Context switching stayed low, usually single digits to low hundreds per second.
- CPU migrations were near zero for most intervals.

`turbostat` on `A1` (`traces/extra_profiles/A1_turbostat/A1_turbostat.txt`):

- Sampled package/core idle residency was consistently very high during the run, commonly in the `95-99%` range for deep idle columns.
- Package temperatures in the sampled tail were in the low-to-mid `30C` range.
- The paired workload summary (`10` tasks) recorded `56` LLM calls and `55` tool calls in `22.782s`.

## High-Level Takeaways

- On this Xeon + 4xV100 CloudLab node, enabling `C6` did not materially hurt `A1`, `A2`, or `A5`; median wall-time changes stayed within about `1%`.
- `A4` was the workload most sensitive to `C6`, with a median slowdown of about `7.7%`.
- When RAPL data was valid, `c6on` usually reduced CPU+DRAM energy, especially for `A5`.
- The largest end-to-end variance came from external tool latency (`A3` web search), not from model inference.
- The scaling sweep suggests `A2` begins to saturate earlier than `A1`, which matches the plan's expectation that retrieval-heavy agentic work becomes CPU-limited sooner.

## Files of Interest

- Aggregate CSV: [summary_table.csv](/c:/Users/Prodyut/Downloads/cstates_master/agentic_experiments/analysis/results/summary_table.csv)
- This summary: [agentic_experiment_summary.md](/c:/Users/Prodyut/Downloads/cstates_master/agentic_experiments/analysis/results/agentic_experiment_summary.md)
- Raw traces: [traces](/c:/Users/Prodyut/Downloads/cstates_master/agentic_experiments/traces)

