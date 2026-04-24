#!/usr/bin/env python3
import argparse
import csv
import glob
import json
import os
from collections import defaultdict

import matplotlib.pyplot as plt


def percentile(values, p):
    if not values:
        return 0.0
    xs = sorted(values)
    if len(xs) == 1:
        return float(xs[0])
    idx = (len(xs) - 1) * (p / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(xs) - 1)
    frac = idx - lo
    return float(xs[lo] * (1.0 - frac) + xs[hi] * frac)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def parse_run_name(name):
    out = {"workload": "", "concurrency": "", "mode": "", "trial": ""}
    import re
    m = re.search(r"(A\d)_c(\d+)_(.+)_t(\d+)$", name)
    if m:
        out["workload"] = m.group(1)
        out["concurrency"] = int(m.group(2))
        out["mode"] = m.group(3)
        out["trial"] = int(m.group(4))
        return out
    parts = name.split("_")
    for p in parts:
        if p.startswith("A") and len(p) == 2:
            out["workload"] = p
        if p.startswith("c") and p[1:].isdigit():
            out["concurrency"] = int(p[1:])
        if p.startswith("t") and p[1:].isdigit():
            out["trial"] = int(p[1:])
    return out


def floor_analysis(traces_root, output_dir):
    rows = []
    for fp in glob.glob(os.path.join(traces_root, "floor", "gpu*_clk*.csv")):
        bn = os.path.basename(fp).replace(".csv", "")
        # gpu0_clk135
        try:
            left, clk = bn.split("_clk")
            gpu = int(left.replace("gpu", ""))
            clk = int(clk)
        except Exception:
            continue
        data = read_csv(fp)
        p = []
        for r in data:
            try:
                if float(r.get("elapsed_s", 0)) >= 10:
                    p.append(float(r.get("power_W", 0)))
            except Exception:
                pass
        if not p:
            continue
        rows.append(
            {
                "gpu_idx": gpu,
                "clock_MHz": clk,
                "power_p50_W": round(percentile(p, 50), 4),
                "power_p95_W": round(percentile(p, 95), 4),
                "power_avg_W": round(sum(p) / len(p), 4),
            }
        )
    write_csv(os.path.join(output_dir, "floor_characterization.csv"), rows)
    by_gpu = defaultdict(list)
    for r in rows:
        by_gpu[r["gpu_idx"]].append((r["clock_MHz"], r["power_p50_W"]))
    if by_gpu:
        plt.figure(figsize=(7, 4))
        for g, pts in sorted(by_gpu.items()):
            pts = sorted(pts)
            xs = [x for x, _ in pts]
            ys = [y for _, y in pts]
            plt.plot(xs, ys, marker="o", label=f"gpu{g}")
        plt.xlabel("Locked SM Clock (MHz)")
        plt.ylabel("Median Power (W)")
        plt.title("Power vs Clock (Floor Characterization)")
        plt.grid(alpha=0.3)
        plt.legend()
        plt.tight_layout()
        plt.savefig(os.path.join(output_dir, "plots", "power_vs_clock_floor.png"), dpi=140)
        plt.close()
    return rows


def ramp_analysis(traces_root, output_dir):
    req_csv = os.path.join(traces_root, "rampup", "rampup_requests.csv")
    rows = read_csv(req_csv)
    out = []
    for r in rows:
        out.append(
            {
                "mode": r.get("mode", ""),
                "max_tokens": int(float(r.get("max_tokens", 0) or 0)),
                "trial": int(float(r.get("trial", 0) or 0)),
                "ttft_ms": float(r.get("ttft_ms", 0) or 0),
                "total_ms": float(r.get("total_ms", 0) or 0),
                "clock_ramp_ms": float(r.get("clock_ramp_ms", 0) or 0),
            }
        )
    write_csv(os.path.join(output_dir, "rampup_characterization.csv"), out)
    if out:
        vals = [r["clock_ramp_ms"] for r in out if r["clock_ramp_ms"] > 0]
        if vals:
            plt.figure(figsize=(6, 4))
            plt.hist(vals, bins=25)
            plt.xlabel("Clock Ramp (ms)")
            plt.ylabel("Count")
            plt.title("Ramp Latency Histogram")
            plt.tight_layout()
            plt.savefig(os.path.join(output_dir, "plots", "ramp_latency_histogram.png"), dpi=140)
            plt.close()
    return out


def clock_lock_analysis(traces_root, output_dir):
    # Read summary table and filter clock_lock runs.
    summary_path = os.path.join(output_dir, "summary_table.csv")
    rows = read_csv(summary_path)
    phase_rows = [r for r in rows if str(r.get("phase_dir", "")).startswith("clock_lock")]
    agg = defaultdict(list)
    for r in phase_rows:
        name = r.get("run_name", "")
        parsed = parse_run_name(name)
        wl = parsed["workload"] or r.get("workload", "")
        c = parsed["concurrency"] or r.get("concurrency", "")
        mode = parsed["mode"] or "unknown"
        key = (wl, c, mode)
        agg[key].append(r)
    out = []
    for (wl, c, mode), rs in agg.items():
        durs = [float(x.get("duration_s", 0) or 0) for x in rs]
        en = [float(x.get("total_energy_J", 0) or 0) for x in rs]
        llm = [float(x.get("llm_busy_time_s", 0) or 0) for x in rs]
        out.append(
            {
                "workload": wl,
                "concurrency": c,
                "mode": mode,
                "duration_s_median": round(percentile(durs, 50), 4),
                "total_energy_J_median": round(percentile(en, 50), 4),
                "llm_avg_duration_s": round(sum(llm) / max(1, len(llm)), 4),
            }
        )
    # regression/savings vs default
    base = {}
    for r in out:
        if r["mode"] == "default":
            base[(r["workload"], r["concurrency"])] = r
    for r in out:
        b = base.get((r["workload"], r["concurrency"]))
        if not b:
            continue
        r["wall_time_regression_vs_default_pct"] = round(
            100.0 * ((r["duration_s_median"] - b["duration_s_median"]) / max(1e-9, b["duration_s_median"])),
            4,
        )
        r["energy_savings_vs_default_pct"] = round(
            100.0 * ((b["total_energy_J_median"] - r["total_energy_J_median"]) / max(1e-9, b["total_energy_J_median"])),
            4,
        )
    write_csv(os.path.join(output_dir, "clock_lock_ab.csv"), out)

    # Pareto plot
    if out:
        plt.figure(figsize=(6, 4))
        for r in out:
            if "wall_time_regression_vs_default_pct" not in r:
                continue
            x = r["wall_time_regression_vs_default_pct"]
            y = r.get("energy_savings_vs_default_pct", 0)
            plt.scatter(x, y, label=r["mode"])
        plt.xlabel("Wall-time Regression vs Default (%)")
        plt.ylabel("Energy Savings vs Default (%)")
        plt.title("Clock-Lock Pareto")
        plt.grid(alpha=0.3)
        handles, labels = plt.gca().get_legend_handles_labels()
        uniq = dict(zip(labels, handles))
        plt.legend(uniq.values(), uniq.keys())
        plt.tight_layout()
        plt.savefig(os.path.join(output_dir, "plots", "clock_lock_pareto.png"), dpi=140)
        plt.close()
    return out


def write_report(output_dir, floor_rows, ramp_rows, lock_rows):
    summary_rows = read_csv(os.path.join(output_dir, "summary_table.csv"))
    phase3 = [r for r in summary_rows if str(r.get("phase_dir", "")).startswith("sweep")]
    med_gap = percentile([float(r.get("gap_energy_frac", 0) or 0) for r in phase3], 50) if phase3 else 0.0
    max_gap = max([float(r.get("gap_energy_frac", 0) or 0) for r in phase3], default=0.0)
    floor_delta_ok = False
    if floor_rows:
        by_gpu = defaultdict(list)
        for r in floor_rows:
            by_gpu[r["gpu_idx"]].append(r)
        deltas = []
        for _, rs in by_gpu.items():
            rs = sorted(rs, key=lambda x: x["clock_MHz"])
            deltas.append(rs[-1]["power_p50_W"] - rs[0]["power_p50_W"])
        floor_delta_ok = all(d >= 20 for d in deltas) if deltas else False
    ramp_ok = False
    if ramp_rows:
        ramp_ms = [r["clock_ramp_ms"] for r in ramp_rows if r["clock_ramp_ms"] > 0]
        ramp_ok = percentile(ramp_ms, 50) <= 100 if ramp_ms else False
    lock_ok = False
    if lock_rows:
        for r in lock_rows:
            if r["mode"] == "lock_low":
                e = r.get("energy_savings_vs_default_pct", -999)
                w = r.get("wall_time_regression_vs_default_pct", 999)
                if e >= 10 and w <= 20:
                    lock_ok = True
                    break
    moat = floor_delta_ok and ramp_ok and (max_gap >= 0.15 or med_gap >= 0.15) and lock_ok
    report = [
        "# V4 Report",
        "",
        f"- floor_delta_pass: `{floor_delta_ok}`",
        f"- ramp_latency_pass: `{ramp_ok}`",
        f"- phase3_median_gap_energy_frac: `{med_gap:.4f}`",
        f"- phase3_max_gap_energy_frac: `{max_gap:.4f}`",
        f"- lock_low_energy_latency_pass: `{lock_ok}`",
        f"- verdict_moat_confirmed: `{moat}`",
        "",
        "Generated from `analysis/v4_postprocess.py`.",
    ]
    with open(os.path.join(output_dir, "v4_report.md"), "w") as f:
        f.write("\n".join(report) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--traces_root", default="traces_v4")
    ap.add_argument("--output_dir", default="analysis/results_v4")
    args = ap.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    os.makedirs(os.path.join(args.output_dir, "plots"), exist_ok=True)
    floor_rows = floor_analysis(args.traces_root, args.output_dir)
    ramp_rows = ramp_analysis(args.traces_root, args.output_dir)
    lock_rows = clock_lock_analysis(args.traces_root, args.output_dir)
    write_report(args.output_dir, floor_rows, ramp_rows, lock_rows)
    print("Postprocess complete")


if __name__ == "__main__":
    main()
