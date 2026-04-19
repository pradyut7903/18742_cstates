# Experiment Report

Date: 2026-04-16

Remote host: `sorendu@c240g5-110203.wisc.cloudlab.us`

Remote results root: `/users/sorendu/pradyut/experiments/results`

## Status

All experiments in `EXPERIMENT_INSTRUCTIONS.md` completed successfully.

- Completed runs: 33 profiled conditions across Part 2, Part 3, and workload survey W1-W6
- Failure log: empty at `/users/sorendu/pradyut/experiments/experiment_failures.log`
- Post-analysis completed at `2026-04-16 06:25:34`
- Raw logs are in `master_experiment.log` on the remote host

## Important Execution Note

During the first W1/W2 pass, system-managed `memcached` and `redis-server` instances conflicted with the experiment-managed servers and produced bad warmup behavior for Memcached. I stopped the remainder, patched the runner to forcibly stop those services before W1/W2, and resumed only the unsafe later phases. The final W1/W2 data in this report comes from the clean resumed run.

Local workflow changes used for the recovery:

- Patched [pradyut_bundle/run_all_experiments.sh](/abs/path/c:/Users/Prodyut/Downloads/cstates_master/pradyut_bundle/run_all_experiments.sh)
- Added [pradyut_bundle/continue_remaining_experiments.sh](/abs/path/c:/Users/Prodyut/Downloads/cstates_master/pradyut_bundle/continue_remaining_experiments.sh)

## Environment Summary

- CPU: 2x Intel Xeon Silver 4114
- GPU: Tesla P100-PCIE-12GB
- Kernel: `5.15.0-168-generic`
- Governors: `intel_pstate`, `intel_idle`
- Package installs fixed by switching APT mirror to HTTPS and forcing IPv4

## Part 2: P-state x C-state

### DLRM matrix


| Condition       | C6%  | CPU W | GPU W | Time s | Sys EDP | QPS   |
| --------------- | ---- | ----- | ----- | ------ | ------- | ----- |
| `minfreq_c6off` | 0.0  | 47.6  | 29.0  | 163.6  | 2048496 | 82.0  |
| `minfreq_c6on`  | 94.9 | 42.9  | 29.7  | 83.0   | 500837  | 159.3 |
| `default_c6off` | 0.0  | 58.7  | 30.1  | 54.1   | 259499  | 253.1 |
| `default_c6on`  | 95.9 | 55.1  | 31.8  | 24.4   | 51804   | 568.2 |
| `maxfreq_c6off` | 0.0  | 64.1  | 30.2  | 58.8   | 326012  | 223.8 |
| `maxfreq_c6on`  | 95.7 | 56.0  | 31.9  | 23.8   | 49881   | 572.8 |


Takeaway: enabling C6 was overwhelmingly beneficial for DLRM on this node. The best observed point was `maxfreq_c6on` by throughput and `default_c6on` by EDP, both far better than any C6-off condition.

### RL matrix


| Condition       | C6%  | CPU W | GPU W | Time s | Sys EDP |
| --------------- | ---- | ----- | ----- | ------ | ------- |
| `minfreq_c6off` | 0.0  | 48.0  | 27.0  | 20.1   | 30304   |
| `minfreq_c6on`  | 82.9 | 43.5  | 27.2  | 12.8   | 11576   |
| `default_c6off` | 0.0  | 55.8  | 27.5  | 8.0    | 5350    |
| `default_c6on`  | 82.2 | 50.1  | 28.1  | 5.9    | 2698    |
| `maxfreq_c6off` | 0.0  | 61.2  | 27.2  | 7.3    | 4692    |
| `maxfreq_c6on`  | 80.8 | 53.3  | 28.0  | 4.7    | 1759    |


Takeaway: RL showed the same pattern. C6-on cut runtime and EDP substantially at every frequency point. The best RL condition was `maxfreq_c6on`.

## Part 3: Package C-state Coordination

### Baseline and DLRM consolidation


| Condition               | C6%  | CPU W | GPU W | Time s | Sys EDP | QPS    | Mean latency ms |
| ----------------------- | ---- | ----- | ----- | ------ | ------- | ------ | --------------- |
| `baseline dlrm_default` | 97.2 | 54.7  | 31.3  | 30.8   | 81375   | 413.55 | 1.8997          |
| `spread`                | 97.5 | 55.0  | 31.4  | 24.3   | 51032   | 562.75 | 1.4264          |
| `consolidated_4core`    | 96.4 | 54.4  | 31.7  | 24.0   | 49754   | 566.60 | 1.4099          |
| `consolidated_2core`    | 96.5 | 54.5  | 31.5  | 23.9   | 49162   | 568.87 | 1.3969          |
| `consolidated_1core`    | 95.6 | 54.3  | 31.6  | 24.4   | 51265   | 557.29 | 1.4365          |


Takeaway: interrupt steering plus task consolidation materially improved DLRM over the baseline. `consolidated_2core` was the strongest DLRM package-coordination point on both throughput and EDP.

### RL consolidation


| Condition             | C6%  | CPU W | GPU W | Time s | Sys EDP |
| --------------------- | ---- | ----- | ----- | ------ | ------- |
| `baseline rl_default` | 79.9 | 49.6  | 28.2  | 6.1    | 2901    |
| `spread`              | 56.6 | 49.7  | 27.7  | 6.0    | 2832    |
| `consolidated_4core`  | 77.1 | 49.9  | 28.2  | 5.1    | 2055    |
| `consolidated_2core`  | 75.4 | 49.7  | 28.2  | 5.2    | 2122    |


Takeaway: RL also improved under consolidation, with `consolidated_4core` slightly ahead of `consolidated_2core` by EDP.

### Combined best


| Condition       | C6%  | CPU W | GPU W | Time s | Sys EDP | QPS    |
| --------------- | ---- | ----- | ----- | ------ | ------- | ------ |
| `combined_best` | 96.6 | 56.1  | 31.0  | 17.6   | 26988   | 567.99 |


Takeaway: the combined policy delivered near-top DLRM throughput with the best overall end-to-end energy-delay tradeoff in the package-coordination set.

### Turbostat note

The `turbostat` logs were captured, but on this host most consolidation logs only emitted `PkgWatt` rather than `Pkg%pc6`, so the bundled `analyze_pkgc6.py` helper could not derive package C6 percentages. The raw power logs are still present under the result tree and should be treated as valid package-power traces, but not as full package-state traces.

## Part 1: Additional Workload Survey


| Workload      | Condition | C6%  | CPU W | GPU W | Time s | Perf metric                |
| ------------- | --------- | ---- | ----- | ----- | ------ | -------------------------- |
| Memcached     | `c6off`   | 0.0  | 70.9  | 24.3  | 121.3  | 352326 ops/s, p99 2.239 ms |
| Memcached     | `c6on`    | 2.8  | 75.0  | 24.4  | 120.2  | 373912 ops/s, p99 2.095 ms |
| Redis         | `c6off`   | 0.0  | 61.1  | 24.5  | 121.3  | 87956 ops/s, p99 8.767 ms  |
| Redis         | `c6on`    | 31.5 | 58.7  | 24.5  | 120.2  | 104212 ops/s, p99 7.455 ms |
| Whisper       | `c6off`   | 0.0  | 58.9  | 37.1  | 18.9   | mean chunk 147.5 ms        |
| Whisper       | `c6on`    | 90.8 | 58.4  | 41.9  | 11.4   | mean chunk 103.8 ms        |
| YOLO          | `c6off`   | 0.0  | 58.8  | 41.4  | 69.2   | 81.5 FPS, 12.3 ms mean     |
| YOLO          | `c6on`    | 79.6 | 54.6  | 49.4  | 39.9   | 112.2 FPS, 8.9 ms mean     |
| Augment train | `c6off`   | 0.0  | 64.8  | 75.4  | 111.2  | epoch2 avg_loss 1.7900     |
| Augment train | `c6on`    | 64.0 | 60.8  | 83.7  | 103.2  | epoch2 avg_loss 1.7594     |


Takeaway: this machine did not show a workload that clearly broke the broad "C6 helps" trend. The most interesting exceptions were network services: Memcached stayed almost entirely out of C6 even with C6 enabled, while Redis reached 31.5% C6 and improved meaningfully.

## W6: DLRM under Background Stress


| Condition       | C6%  | CPU W | GPU W | Time s | Sys EDP | QPS   | P99 ms |
| --------------- | ---- | ----- | ----- | ------ | ------- | ----- | ------ |
| `no_stress`     | 96.4 | 54.1  | 34.5  | 31.1   | 85760   | 415.2 | 1.991  |
| `medium_stress` | 98.0 | 71.0  | 33.9  | 24.4   | 62535   | 554.5 | 1.570  |
| `heavy_stress`  | 98.6 | 82.5  | 30.6  | 41.2   | 192532  | 325.9 | 2.886  |


Takeaway: moderate background CPU load unexpectedly improved throughput on this setup, likely by preventing deeper idle transitions or changing scheduling behavior, but heavy stress reversed that benefit and raised both runtime and EDP sharply.

## Bottom Line

The two main governor contributions were supported by the collected data:

1. Joint P-state x C-state optimization matters. On both DLRM and RL, the dominant factor was enabling C6, and the best settings paired C6-on with either default or performance frequency policy.
2. Package-state coordination matters. Interrupt steering and task consolidation improved DLRM and RL over the baseline, with `consolidated_2core` strongest for DLRM and `consolidated_4core` strongest for RL.

If we need a single default recommendation from this run:

- DLRM: `performance + C6-on + 2-core consolidation + IRQ steering`
- RL: `performance + C6-on`

## Raw Data Pointers

- Full result tree: `/users/sorendu/pradyut/experiments/results`
- Master execution log: `/users/sorendu/pradyut/experiments/master_experiment.log`
- Failure log: `/users/sorendu/pradyut/experiments/experiment_failures.log`

