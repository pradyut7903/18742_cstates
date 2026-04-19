#!/usr/bin/env python3
"""
Master summary across all experiments.
Produces a single table with: workload, condition, C6%, CPU power, GPU power,
performance metric, System EDP.
"""
import csv
import json
import os
import statistics
import sys


def safe_mean(vals):
    return round(statistics.mean(vals), 2) if vals else 0


def parse_idle(path):
    counts = {}
    total = 0
    try:
        with open(path) as f:
            for row in csv.DictReader(f):
                name = row.get("state_name", "?")
                counts[name] = counts.get(name, 0) + 1
                total += 1
    except Exception:
        pass
    c6_pct = round(counts.get("C6", 0) / total * 100, 1) if total else 0
    return total, c6_pct


def parse_rapl(path):
    vals = []
    try:
        with open(path) as f:
            for row in csv.DictReader(f):
                pkg = 0
                for k, v in row.items():
                    if "package" in k and "dram" not in k:
                        try:
                            pkg += float(v)
                        except Exception:
                            pass
                if pkg > 0:
                    vals.append(pkg)
    except Exception:
        pass
    return safe_mean(vals)


def parse_gpu(path):
    power, util = [], []
    try:
        with open(path) as f:
            for row in csv.DictReader(f):
                try:
                    power.append(float(row.get("gpu0_power_W", "0").strip()))
                except Exception:
                    pass
                try:
                    util.append(float(row.get("gpu0_util_pct", "0").strip()))
                except Exception:
                    pass
    except Exception:
        pass
    return safe_mean(power), safe_mean(util)


def parse_meta(path):
    try:
        with open(path) as f:
            return json.load(f).get("train_duration_s", 0)
    except Exception:
        return 0


results_base = (
    sys.argv[1] if len(sys.argv) > 1 else "/users/sorendu/pradyut/experiments/results"
)

print(
    f"{'Experiment':<35} {'Cond':<20} {'Events':>8} {'C6%':>6} {'CPU_W':>7} {'GPU_W':>7} {'GPU%':>6} {'Time_s':>8} {'Sys_EDP':>12}"
)
print("=" * 120)

for exp_dir in sorted(os.listdir(results_base)):
    exp_path = os.path.join(results_base, exp_dir)
    if not os.path.isdir(exp_path):
        continue
    for cond in sorted(os.listdir(exp_path)):
        cond_path = os.path.join(exp_path, cond)
        if not os.path.isdir(cond_path):
            continue
        if not os.path.exists(os.path.join(cond_path, "rapl_trace.csv")):
            continue

        total, c6_pct = parse_idle(os.path.join(cond_path, "idle_events.csv"))
        cpu_w = parse_rapl(os.path.join(cond_path, "rapl_trace.csv"))
        gpu_w, gpu_util = parse_gpu(os.path.join(cond_path, "gpu_trace.csv"))
        time_s = parse_meta(os.path.join(cond_path, "run_metadata.json"))
        sys_e = (cpu_w + gpu_w) * time_s
        sys_edp = sys_e * time_s if time_s > 0 else 0

        print(
            f"{exp_dir:<35} {cond:<20} {total:>8} {c6_pct:>5.1f}% {cpu_w:>7.1f} {gpu_w:>7.1f} {gpu_util:>5.1f}% {time_s:>8.1f} {sys_edp:>12.0f}"
        )
