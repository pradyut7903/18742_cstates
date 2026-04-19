# Follow-up Experiment Report

Date: 2026-04-16

This report covers the follow-up batch in `EXPERIMENT_NEXT_DATA.md` and the local download of the full remote results tree. The original April 16 experiment batch remains summarized in [EXPERIMENT_REPORT_2026-04-16.md](/c:/Users/Prodyut/Downloads/cstates_master/EXPERIMENT_REPORT_2026-04-16.md).

## Result locations

- Full downloaded remote results: [downloaded_results_remote/results_2026-04-16](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16)
- New follow-up artifacts: [downloaded_results_remote/results_2026-04-16/e_next](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next)
- Follow-up analysis bundle: [downloaded_results_remote/results_2026-04-16/e_next/analysis](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis)

## Completion summary

Completed:

- Tier A analysis A1-A4
- Tier B measurements B1-B6
- Tier C packaging C1-C2
- Full remote results download to local PC

Not run:

- B7 `nohz_full` reboot experiment

## Tier A analysis

From [idle_compare_summary.json](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/idle_compare_summary.json):

- Memcached `c6on`: `97.30%` of idle events were `<276us`, median `19us`, p99 `3932us`, C6 event fraction `2.761%`.
- Redis `c6on`: `74.07%` of idle events were `<276us`, median `59us`, p99 `7936us`, C6 event fraction `31.486%`.
- DLRM `default_c6on`: only `8.52%` of idle events were `<276us`, median `3976us`, p99 `1.10s`, C6 event fraction `95.874%`.

This preserves the main mechanism story from the first report: DLRM has long, regular idle windows and reaches C6 very often; Memcached has overwhelmingly short idle windows and rarely reaches C6; Redis sits in between.

From [memcached_oracle_gap.json](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/memcached_oracle_gap.json):

- Memcached shallow-miss rate was only `0.053%`.
- DLRM reference shallow-miss rate was `0.921%`.

Under this conservative oracle, Memcached's low C6 use is explained mainly by short idle intervals rather than frequent obvious "should-have-used-C6" misses.

From [memcached_per_core_c6.csv](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/memcached_per_core_c6.csv):

- The hottest Memcached cores had very low C6 event fractions, often near `1%`.
- Several lightly used cores were near `100%`, confirming strong per-core skew.

## Unified workload view

From [master_figure_data.json](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/master_figure_data.json) and [unified_edp_table.csv](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/unified_edp_table.csv):

- DLRM: C6 event fraction `95.874%`, EDP reduction `80.0%`, throughput gain `124.5%`.
- RL: C6 event fraction `82.158%`, EDP reduction `49.6%`, runtime improvement `26.7%`.
- Whisper: C6 event fraction `90.823%`, EDP reduction `62.2%`, mean chunk latency improved `29.6%`.
- YOLO: C6 event fraction `79.629%`, EDP reduction `65.5%`, FPS improved `37.7%`.
- Redis: C6 event fraction `31.486%`, EDP reduction `4.5%`.
- Memcached: C6 event fraction `2.761%`, EDP worsened by `2.7%`.

This keeps the same main conclusion as the original batch: C6 is strongly beneficial for workloads with long idle windows, mildly beneficial for Redis, and not helpful for Memcached at this offered load.

## B1 package-C-state redo

Artifacts:

- [turbostat_probe.txt](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/turbostat_probe.txt)
- [pkgc6_redo](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/pkgc6_redo)

Outcome:

- `turbostat` accepted the run, but this kernel/CPU build did not emit parseable `Pkg%pc6` columns in the actual table output.
- The redo still produced valid profiler directories and fallback turbostat logs using `PkgWatt`-style columns.

So B1 completed as a fallback capture, not as a successful `Pkg%pc6` measurement.

## B2/B3 load sweeps

Memcached sweep:

- `clients=10,threads=4`: `288588 ops/s`, p99 `0.239 ms`
- `clients=25,threads=4`: `290156 ops/s`, p99 `0.599 ms`
- `clients=50,threads=8`: `383171 ops/s`, p99 `2.039 ms`
- `clients=100,threads=8`: `383079 ops/s`, p99 `4.063 ms`
- Mid-load `c6off` contrast at `50/8`: `361534 ops/s`, p99 `2.143 ms`

Using sampled `cstate_trace.csv`, Memcached C6 residency stayed very high in time terms but dropped slightly with load: about `99.05%` at `10/4` to `97.49%` at `100/8`. Event-level C6 usage remained low because the workload generates many short idle windows.

Redis sweep:

- `clients=10,threads=4`: `128175 ops/s`, p99 `0.575 ms`
- `clients=25,threads=4`: `126391 ops/s`, p99 `1.527 ms`
- `clients=50,threads=8`: `104426 ops/s`, p99 `7.391 ms`
- `clients=100,threads=8`: `104556 ops/s`, p99 `15.167 ms`
- Mid-load `c6off` contrast at `50/8`: `88236 ops/s`, p99 `8.703 ms`

Redis shows the cleaner contrast: the `50/8` C6-on point clearly outperformed C6-off in both throughput and p99 latency.

## B4 cpuidle governor A/B

Artifacts:

- [governor_probe.txt](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/teo_vs_menu/governor_probe.txt)
- [teo_vs_menu](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/teo_vs_menu)

`teo` was available and the rerun succeeded.

Redis:

- `menu`: `108862 ops/s`, p99 `7.135 ms`
- `teo`: `106951 ops/s`, p99 `7.199 ms`

Memcached:

- `menu`: `399184 ops/s`, p99 `1.967 ms`
- `teo`: `375239 ops/s`, p99 `2.143 ms`

Using sampled residence, `menu` also retained slightly more C6 than `teo` on both Redis (`95.0%` vs `92.0%`) and Memcached (`97.5%` vs `96.5%`). In this batch, `menu` was modestly better than `teo`.

## B5 IRQ steering on Memcached

Artifacts:

- [memcached_irq](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/memcached_irq)
- [memcached_irq_control_per_core_c6.csv](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/memcached_irq_control_per_core_c6.csv)
- [memcached_irq_steered_per_core_c6.csv](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/analysis/memcached_irq_steered_per_core_c6.csv)

Results:

- Control: `263278 ops/s`, p99 `16.895 ms`
- IRQ steered: `260526 ops/s`, p99 `17.279 ms`

The pinned client cores `2-5` remained the least-C6 cores in both runs, and steering IRQs to CPUs `0-1` did not materially improve throughput or tail latency. This is best recorded as a null result.

## B6 DLRM stress sweep

From [summary.csv](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/dlrm_stress_sweep/summary.csv):

- `stress-ng --cpu 0`: `553.3 QPS`
- `--cpu 2`: `535.2 QPS`
- `--cpu 4`: `526.6 QPS`
- `--cpu 6`: `541.9 QPS`
- `--cpu 8`: `519.1 QPS`

In this repeat, the best point was `N=0`; the earlier medium-stress bump did not reproduce. The follow-up sweep therefore points toward the earlier anomaly being unstable rather than a strong interior optimum.

## Reproducibility snapshot

Saved under:

- [uname.txt](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/uname.txt)
- [cmdline.txt](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/cmdline.txt)
- [sysctl_sched_sample.txt](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/sysctl_sched_sample.txt)
- [governors.txt](/c:/Users/Prodyut/Downloads/cstates_master/downloaded_results_remote/results_2026-04-16/e_next/governors.txt)

## Notes and caveats

- `B1` fallback only: no parseable `Pkg%pc6` output was available from this `turbostat` build.
- `B7` was intentionally skipped because it required reboot-level changes.
- Two RAPL-derived rows in the generated tables show impossible negative package power:
  - `e_augment/c6off`
  - `e_next/dlrm_stress_sweep/stress_cpu_8`

Those rows should be treated as counter/parsing artifacts for power/EDP analysis. Their workload performance logs are still present and valid.

## Bottom line

The follow-up batch strengthens the earlier story:

- Idle-window shape, not just "governor mistakes," explains why Memcached rarely reaches C6.
- Redis benefits from C6 and remains much more C6-friendly than Memcached.
- `menu` beat `teo` slightly on these bursty network workloads.
- The DLRM medium-stress anomaly did not reproduce in the sweep.
- All completed follow-up artifacts and the full prior experiment tree were successfully downloaded to the local machine.
