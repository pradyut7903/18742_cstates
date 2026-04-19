#!/usr/bin/env python3
"""
Reconstruct per-core idle timelines from idle_events.csv.
Compute: what fraction of time were ALL socket-0 cores idle simultaneously?
This is the theoretical maximum Pkg%pc6.
"""
import csv
import sys

import numpy as np

SOCKET0_CORES = list(range(0, 10)) + list(range(20, 30))


def analyze(path):
    events = []
    with open(path) as f:
        for row in csv.DictReader(f):
            if row.get("event") != "idle_complete":
                continue
            cpu = int(row["cpu"])
            ts = float(row["timestamp_s"])
            dur_s = float(row["duration_us"]) / 1e6
            if cpu in SOCKET0_CORES:
                events.append((ts - dur_s, ts, cpu))

    if not events:
        print("No socket-0 idle events found")
        return

    t_min = min(e[0] for e in events)
    t_max = max(e[1] for e in events)
    duration = t_max - t_min

    bin_us = 100
    n_bins = int((duration * 1e6) / bin_us) + 1
    core_idle = np.zeros((len(SOCKET0_CORES), n_bins), dtype=bool)

    core_idx = {c: i for i, c in enumerate(SOCKET0_CORES)}
    for idle_start, idle_end, cpu in events:
        ci = core_idx.get(cpu)
        if ci is None:
            continue
        b_start = int((idle_start - t_min) * 1e6 / bin_us)
        b_end = int((idle_end - t_min) * 1e6 / bin_us)
        b_start = max(0, b_start)
        b_end = min(n_bins, b_end)
        core_idle[ci, b_start:b_end] = True

    all_idle = np.all(core_idle, axis=0)
    pct_all_idle = np.mean(all_idle) * 100

    per_core_pct = [np.mean(core_idle[i]) * 100 for i in range(len(SOCKET0_CORES))]
    avg_per_core = np.mean(per_core_pct)

    print(f"Duration: {duration:.1f}s, Bins: {n_bins}")
    print(f"Avg per-core idle%: {avg_per_core:.1f}%")
    print(
        f"ALL cores idle simultaneously: {pct_all_idle:.1f}% (theoretical max Pkg%pc6)"
    )
    print(
        f"Gap (per-core avg - all-core): {avg_per_core - pct_all_idle:.1f} percentage points"
    )


if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(f"\n=== {path} ===")
        analyze(path)
