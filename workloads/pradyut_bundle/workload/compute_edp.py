#!/usr/bin/env python3
"""Compute System EDP for P-state x C-state experiment matrix."""
import csv
import json
import os
import sys


def parse_rapl(path):
    vals = {"pkg0": [], "pkg1": []}
    with open(path) as f:
        for row in csv.DictReader(f):
            for k, v in row.items():
                try:
                    val = float(v)
                    if "package-0" in k and "dram" not in k:
                        vals["pkg0"].append(val)
                    elif "package-1" in k and "dram" not in k:
                        vals["pkg1"].append(val)
                except Exception:
                    pass
    pkg0 = sum(vals["pkg0"]) / len(vals["pkg0"]) if vals["pkg0"] else 0
    pkg1 = sum(vals["pkg1"]) / len(vals["pkg1"]) if vals["pkg1"] else 0
    return pkg0 + pkg1


def parse_gpu_power(path):
    vals = []
    with open(path) as f:
        for row in csv.DictReader(f):
            try:
                vals.append(float(row.get("gpu0_power_W", "0").strip()))
            except Exception:
                pass
    return sum(vals) / len(vals) if vals else 0


def parse_duration(path):
    with open(path) as f:
        d = json.load(f)
    return d.get("train_duration_s", 0)


def parse_dlrm_throughput(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        d = json.load(f)
    return d.get("throughput_qps", None)


results_dir = (
    sys.argv[1]
    if len(sys.argv) > 1
    else "/users/sorendu/pradyut/experiments/results/e_pstate_dlrm"
)

print(
    f"{'Condition':<25} {'CPU_W':>7} {'GPU_W':>7} {'Time_s':>8} {'CPU_E_J':>9} {'GPU_E_J':>9} {'Sys_E_J':>9} {'Sys_EDP':>12} {'QPS':>8}"
)
print("-" * 100)

for cond in sorted(os.listdir(results_dir)):
    d = os.path.join(results_dir, cond)
    if not os.path.isdir(d):
        continue
    try:
        cpu_w = parse_rapl(os.path.join(d, "rapl_trace.csv"))
        gpu_w = parse_gpu_power(os.path.join(d, "gpu_trace.csv"))
        time_s = parse_duration(os.path.join(d, "run_metadata.json"))
        cpu_e = cpu_w * time_s
        gpu_e = gpu_w * time_s
        sys_e = cpu_e + gpu_e
        sys_edp = sys_e * time_s

        qps = parse_dlrm_throughput(os.path.join(d, "dlrm_output", "dlrm_summary.json"))
        qps_str = f"{qps:.1f}" if qps else "N/A"

        print(
            f"{cond:<25} {cpu_w:>7.1f} {gpu_w:>7.1f} {time_s:>8.1f} {cpu_e:>9.0f} {gpu_e:>9.0f} {sys_e:>9.0f} {sys_edp:>12.0f} {qps_str:>8}"
        )
    except Exception as e:
        print(f"{cond:<25} ERROR: {e}")
