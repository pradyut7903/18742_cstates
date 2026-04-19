# Follow-up ML Histogram Analysis

Date: 2026-04-17

This note extends the histogram-style analysis from [EXPERIMENT_NEXT_REPORT_2026-04-16_REASON_FOR_MEMCACHED.md](docs/EXPERIMENT_NEXT_REPORT_2026-04-16_REASON_FOR_MEMCACHED.md) to the three ML workloads in the local download only:

- Whisper
- YOLO
- Augment train

All numbers below were derived from local `idle_events.csv` files under `downloaded_results_remote/results_2026-04-16`. No SSH or remote reruns were used.

## Result locations

- Derived summary: `downloaded_results_remote/results_2026-04-16/e_next/analysis/ml_idle_compare_summary.json`
- Oracle-style gap summary: `downloaded_results_remote/results_2026-04-16/e_next/analysis/ml_oracle_gap.json`
- Per-core C6 fractions:
  - `downloaded_results_remote/results_2026-04-16/e_next/analysis/whisper_per_core_c6.csv`
  - `downloaded_results_remote/results_2026-04-16/e_next/analysis/yolo_per_core_c6.csv`
  - `downloaded_results_remote/results_2026-04-16/e_next/analysis/augment_per_core_c6.csv`

## Method

I used the same thresholds as the memcached/redis follow-up:

- `<276 us`: too short for C6 on this machine
- `276-600 us`: ambiguous zone
- `>=600 us`: C6 should usually be justified
- `>4000 us`: beyond the 250 Hz timer-tick scale, typically very easy C6 opportunities

For each workload I summarized:

- idle-duration histogram mass
- median / p90 / p99 idle duration
- event-level C-state mix
- oracle-style rates:
  - `shallow_miss_rate`: `duration >= 600 us` but state was not `C6`
  - `deep_mistake_rate`: `duration < 276 us` but state was `C6`
- per-core C6 skew

## Whisper

From `ml_idle_compare_summary.json`:

- `16.29%` of idle events were `<276 us`
- `52.05%` were `276-4000 us`
- `31.66%` were `>4000 us`
- median idle was `3973 us`
- p90 was `33.1 ms`
- p99 was `513.8 ms`
- C6 event fraction was `90.815%`

From `ml_oracle_gap.json`:

- shallow-miss rate was only `1.569%`
- deep-mistake rate was `9.103%`
- ambiguous fraction was `2.956%`

Interpretation:

- Whisper is highly C6-friendly. The histogram is still dominated by long idle windows, with over `83%` of events at or above the C6 target residency and nearly a third above `4 ms`.
- The gap from `90.8%` to `100%` C6 is not explained by lots of missed long opportunities. The shallow-miss rate is very small.
- The remaining gap mainly comes from a minority of genuinely short wakeups plus some per-core asymmetry.

From `whisper_per_core_c6.csv`:

- most lightly used cores were near `99-100%` C6
- one clear hot core, CPU `10`, was only `12.758%` C6

So for Whisper, the histogram says the governor mostly had an easy job. C6 was not perfect because a small set of short or coordination-heavy events stayed shallow, not because the workload fundamentally prevented deep idle.

## YOLO

From `ml_idle_compare_summary.json`:

- `34.14%` of idle events were `<276 us`
- `45.38%` were `276-4000 us`
- `20.48%` were `>4000 us`
- median idle was `3691 us`
- p90 was `23.2 ms`
- p99 was `983.1 ms`
- C6 event fraction was `79.629%`

From `ml_oracle_gap.json`:

- shallow-miss rate was `1.590%`
- deep-mistake rate was `16.794%`
- ambiguous fraction was `5.566%`

Interpretation:

- YOLO is clearly less C6-friendly than Whisper, but it is still dominated by many profitable deep-idle opportunities.
- The main reason it does not reach Whisper-like C6 levels is the much larger left tail: about a third of all idle events are below the `276 us` target.
- Even here, missed long opportunities are rare. The shallow-miss rate is again about `1.6%`, which argues against a strong "menu failed to recognize long idles" story.
- Instead, YOLO appears to mix two behaviors: many long GPU-wait windows that enter C6 successfully, plus a substantial stream of short control-side gaps that stay shallow.

From `yolo_per_core_c6.csv`:

- CPU `10` was the standout hot core at only `3.384%` C6
- several other busy cores were still much lower than the rest
- many lightly used cores were effectively always in C6, often `99-100%`

So for YOLO, the histogram explanation is straightforward: C6 falls short of `100%` because the workload produces many more short sub-threshold intervals than Whisper, with extra skew concentrated on a few hot cores.

## Augment Train

From `ml_idle_compare_summary.json`:

- `45.27%` of idle events were `<276 us`
- `40.59%` were `276-4000 us`
- `14.14%` were `>4000 us`
- median idle was `1113 us`
- p90 was `7944 us`
- p99 was `437.5 ms`
- C6 event fraction was `64.012%`

From `ml_oracle_gap.json`:

- shallow-miss rate was `4.549%`
- deep-mistake rate was `15.105%`
- ambiguous fraction was `3.053%`

Interpretation:

- Augment train is the least C6-friendly of the three ML workloads by a wide margin.
- Its histogram shifts much farther left than Whisper or YOLO: nearly half of all idle events are shorter than the C6 target, and only `14.1%` exceed `4 ms`.
- This matches the workload design. The CPU is active in the data pipeline, augmentation workers, and batch preparation much more often, so the CPU sees many short stop-and-go gaps instead of long clean GPU waits.
- There is a bit more evidence of missed deep-idle opportunities here than in Whisper or YOLO, but the bigger story is still workload shape, not a catastrophic governor blind spot.

From `augment_per_core_c6.csv`:

- CPU `10` was only `25.207%` C6
- other hot cores like CPU `2` (`36.459%`) and CPU `21` (`38.633%`) were also low
- meanwhile several cooler cores were near `90-100%` C6

That skew is exactly what we would expect from worker-heavy training: a subset of cores stay busy handling augmentation and input work while the rest can sleep deeply. In other words, Augment train does not miss C6 because the whole machine is uniformly hostile to C6; it misses C6 because a few active cores generate many short idles.

## Cross-workload conclusion

The three ML workloads line up cleanly by histogram shape:

1. Whisper: most C6-friendly
2. YOLO: intermediate
3. Augment train: least C6-friendly

The ordering tracks the share of short idle windows almost perfectly:

- Whisper `<276 us`: `16.29%`
- YOLO `<276 us`: `34.14%`
- Augment `<276 us`: `45.27%`

And the same ordering appears in achieved C6 event fraction:

- Whisper: `90.815%`
- YOLO: `79.629%`
- Augment: `64.012%`

So the histogram-based explanation for "why C6 was not fully achieved" is:

- Whisper still leaves a little C6 on the table, but mostly because of a modest short-idle tail and one hot coordination core.
- YOLO misses more C6 because its short-idle mass is much larger, even though it still has many long GPU-wait intervals.
- Augment train misses the most C6 because the CPU is genuinely busier and produces many short worker-side idle gaps, with strong per-core skew.

This is the same overall mechanism seen in the memcached/redis follow-up: workload idle-window shape explains most of the observed C6 fraction. For these three ML cases, the shift from Whisper to YOLO to Augment is a gradual move from long GPU-wait windows toward shorter CPU-active gaps.
