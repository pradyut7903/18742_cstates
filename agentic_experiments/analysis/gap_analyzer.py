#!/usr/bin/env python3
import argparse
import csv
import json
import math
import os
import re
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


def parse_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def read_json(path, default=None):
    if not os.path.exists(path):
        return {} if default is None else default
    with open(path) as f:
        return json.load(f)


def find_run_dirs(traces_root):
    run_dirs = []
    for root, _, files in os.walk(traces_root):
        if "run_metadata.json" in files:
            run_dirs.append(root)
    return sorted(run_dirs)


def merge_intervals(intervals):
    if not intervals:
        return []
    intervals = sorted(intervals)
    out = [list(intervals[0])]
    for s, e in intervals[1:]:
        if s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def interval_total(intervals):
    return sum(max(0.0, e - s) for s, e in intervals)


def parse_event_windows(event_log_path):
    llm, tool = [], []
    if not os.path.exists(event_log_path):
        return llm, tool, 0, 0
    llm_calls, tool_calls = 0, 0
    with open(event_log_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            et = ev.get("type")
            if et not in ("llm", "tool"):
                continue
            s = ev.get("ts_start_s")
            e = ev.get("ts_end_s")
            d = ev.get("duration_s", 0.0)
            if s is None and e is None:
                continue
            if s is None:
                s = float(e) - float(d)
            if e is None:
                e = float(s) + float(d)
            s = float(s)
            e = float(e)
            if e < s:
                s, e = e, s
            if et == "llm":
                llm.append((s, e))
                llm_calls += 1
            else:
                tool.append((s, e))
                tool_calls += 1
    return llm, tool, llm_calls, tool_calls


def classify_gpu_samples(gpu_rows, llm_windows, tool_windows):
    llm_windows = merge_intervals(llm_windows)
    tool_windows = merge_intervals(tool_windows)
    all_busy = merge_intervals(llm_windows + tool_windows)

    def in_windows(t, windows):
        lo, hi = 0, len(windows) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            s, e = windows[mid]
            if s <= t <= e:
                return True
            if t < s:
                hi = mid - 1
            else:
                lo = mid + 1
        return False

    by_gpu = defaultdict(list)
    for row in gpu_rows:
        try:
            t = float(row.get("elapsed_s", 0))
            gpu = int(float(row.get("gpu_idx", 0)))
            p = float(row.get("power_W", 0))
            by_gpu[gpu].append((t, p, row))
        except Exception:
            continue

    phase_power = {"llm": [], "tool": [], "gap": []}
    per_gpu = defaultdict(lambda: {"power": [], "sm_clock": [], "util": []})
    gap_power_samples = []
    for gpu, samples in by_gpu.items():
        samples.sort(key=lambda x: x[0])
        for t, p, row in samples:
            per_gpu[gpu]["power"].append(p)
            try:
                per_gpu[gpu]["sm_clock"].append(float(row.get("sm_clock_MHz", 0)))
            except Exception:
                pass
            try:
                per_gpu[gpu]["util"].append(float(row.get("util_pct", 0)))
            except Exception:
                pass
            if in_windows(t, llm_windows):
                phase_power["llm"].append(p)
            elif in_windows(t, tool_windows):
                phase_power["tool"].append(p)
            else:
                phase_power["gap"].append(p)
                gap_power_samples.append(p)

    return phase_power, per_gpu, merge_intervals(all_busy), merge_intervals(llm_windows), merge_intervals(tool_windows), gap_power_samples


def rapl_energy_j(rapl_path):
    rows = parse_csv(rapl_path)
    if not rows:
        return 0.0
    interval = 0.25
    if len(rows) > 1:
        try:
            interval = max(1e-6, float(rows[1]["elapsed_s"]) - float(rows[0]["elapsed_s"]))
        except Exception:
            interval = 0.25
    total = 0.0
    for r in rows:
        for k, v in r.items():
            if k.startswith("power_W_"):
                try:
                    total += float(v) * interval
                except Exception:
                    pass
    return total


def gpu_energy_j(gpu_rows):
    by_gpu = defaultdict(list)
    for r in gpu_rows:
        try:
            by_gpu[int(float(r["gpu_idx"]))].append((float(r["elapsed_s"]), float(r["power_W"])))
        except Exception:
            pass
    total = 0.0
    for _, pts in by_gpu.items():
        if len(pts) < 2:
            continue
        pts.sort()
        for i in range(1, len(pts)):
            dt = max(0.0, pts[i][0] - pts[i - 1][0])
            p = 0.5 * (pts[i][1] + pts[i - 1][1])
            total += p * dt
    return total


def parse_workload_and_concurrency(run_name, metadata):
    wl = metadata.get("workload_tag", "")
    c = ""
    t = ""
    m = re.search(r"(A\d)_c(\d+)_t(\d+)", run_name)
    if m:
        return m.group(1), int(m.group(2)), int(m.group(3))
    m2 = re.search(r"(A\d)_c(\d+)_", run_name)
    if m2:
        return m2.group(1), int(m2.group(2)), ""
    m3 = re.search(r"(A\d).*concurrent(\d+)", run_name)
    if m3:
        return m3.group(1), int(m3.group(2)), ""
    return wl or run_name.split("_")[0], c, t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--traces_root", default="traces_v4")
    ap.add_argument("--output_dir", default="analysis/results_v4")
    args = ap.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    gap_plot_dir = os.path.join(args.output_dir, "gap_distribution")
    plots_dir = os.path.join(args.output_dir, "plots")
    os.makedirs(gap_plot_dir, exist_ok=True)
    os.makedirs(plots_dir, exist_ok=True)

    rows = []
    run_dirs = find_run_dirs(args.traces_root)
    for rd in run_dirs:
        run_name = os.path.basename(rd)
        meta = read_json(os.path.join(rd, "run_metadata.json"), default={})
        duration_s = float(meta.get("duration_s", 0.0) or 0.0)
        gpu_rows = parse_csv(os.path.join(rd, "gpu_trace.csv"))
        event_log = os.path.join(rd, "workload_traces", "event_log.jsonl")
        llm_w, tool_w, llm_calls, tool_calls = parse_event_windows(event_log)
        phase_power, per_gpu, busy_w, llm_m, tool_m, gap_power_samples = classify_gpu_samples(gpu_rows, llm_w, tool_w)

        llm_busy = interval_total(llm_m)
        tool_busy = interval_total(tool_m)
        busy = interval_total(busy_w)
        gap_time = max(0.0, duration_s - busy) if duration_s > 0 else 0.0
        gap_frac = gap_time / duration_s if duration_s > 0 else 0.0

        gpu_count = max(1, len(per_gpu))
        gpu_gap_avg = sum(phase_power["gap"]) / max(1, len(phase_power["gap"]))
        gap_energy = gpu_gap_avg * gap_time * gpu_count
        rapl_j = rapl_energy_j(os.path.join(rd, "rapl_trace.csv"))
        gpu_j = gpu_energy_j(gpu_rows)
        total_energy = rapl_j + gpu_j
        gap_energy_frac = gap_energy / total_energy if total_energy > 0 else 0.0

        wl, conc, trial = parse_workload_and_concurrency(run_name, meta)
        row = {
            "run_name": run_name,
            "phase_dir": os.path.relpath(rd, args.traces_root),
            "workload": wl,
            "concurrency": conc,
            "trial": trial,
            "duration_s": round(duration_s, 4),
            "llm_calls": llm_calls,
            "tool_calls": tool_calls,
            "llm_busy_time_s": round(llm_busy, 4),
            "tool_busy_time_s": round(tool_busy, 4),
            "gap_time_s": round(gap_time, 4),
            "gap_time_frac": round(gap_frac, 6),
            "gpu_power_llm_avg_W": round(sum(phase_power["llm"]) / max(1, len(phase_power["llm"])), 4),
            "gpu_power_tool_avg_W": round(sum(phase_power["tool"]) / max(1, len(phase_power["tool"])), 4),
            "gpu_power_gap_avg_W": round(gpu_gap_avg, 4),
            "gap_energy_J": round(gap_energy, 4),
            "total_energy_J": round(total_energy, 4),
            "gap_energy_frac": round(gap_energy_frac, 6),
            "gpu_util_avg_pct": round(sum(sum(v["util"]) for v in per_gpu.values()) / max(1, sum(len(v["util"]) for v in per_gpu.values())), 4),
            "gpu_power_avg_W": round(sum(sum(v["power"]) for v in per_gpu.values()) / max(1, sum(len(v["power"]) for v in per_gpu.values())), 4),
        }
        for gpu_idx in sorted(per_gpu.keys()):
            vals = per_gpu[gpu_idx]["power"]
            sm = per_gpu[gpu_idx]["sm_clock"]
            if vals:
                row[f"gpu{gpu_idx}_power_avg_W"] = round(sum(vals) / len(vals), 4)
                row[f"gpu{gpu_idx}_power_p50_W"] = round(percentile(vals, 50), 4)
                row[f"gpu{gpu_idx}_power_p95_W"] = round(percentile(vals, 95), 4)
            if sm:
                row[f"gpu{gpu_idx}_sm_clock_avg_MHz"] = round(sum(sm) / len(sm), 4)
        rows.append(row)

        if gap_power_samples and isinstance(conc, int):
            plt.figure(figsize=(6, 4))
            plt.hist(gap_power_samples, bins=30)
            plt.xlabel("GPU power during gaps (W)")
            plt.ylabel("Count")
            plt.title(f"{wl} c={conc} gap power")
            plt.tight_layout()
            plt.savefig(os.path.join(gap_plot_dir, f"{wl}_c{conc}_{run_name}.png"), dpi=130)
            plt.close()

    if not rows:
        print("No run directories found")
        return

    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(os.path.join(args.output_dir, "summary_table.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    # Gap vs concurrency
    grouped = defaultdict(list)
    for r in rows:
        wl = r.get("workload")
        c = r.get("concurrency")
        if isinstance(c, int):
            grouped[(wl, c)].append(float(r.get("gap_energy_frac", 0)))
    per_wl = defaultdict(list)
    for (wl, c), vals in grouped.items():
        per_wl[wl].append((c, sum(vals) / len(vals)))

    plt.figure(figsize=(7, 4))
    for wl, pts in sorted(per_wl.items()):
        pts = sorted(pts)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        plt.plot(xs, ys, marker="o", label=wl)
    plt.xlabel("Concurrency")
    plt.ylabel("Gap Energy Fraction")
    plt.title("Gap Energy vs Concurrency")
    plt.grid(alpha=0.3)
    if per_wl:
        plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(args.output_dir, "gap_vs_concurrency.png"), dpi=140)
    plt.close()
    plt.figure(figsize=(7, 4))
    for wl, pts in sorted(per_wl.items()):
        pts = sorted(pts)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        plt.plot(xs, ys, marker="o", label=wl)
    plt.xlabel("Concurrency")
    plt.ylabel("Gap Energy Fraction")
    plt.title("Gap Energy Fraction by Workload/Concurrency")
    plt.grid(alpha=0.3)
    if per_wl:
        plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(plots_dir, "gap_energy_frac_by_workload_concurrency.png"), dpi=140)
    plt.close()

    # Top phase-3 combos for Phase 4
    phase3 = [r for r in rows if str(r.get("phase_dir", "")).startswith("sweep")]
    agg = defaultdict(list)
    for r in phase3:
        wl, c = r.get("workload"), r.get("concurrency")
        if isinstance(c, int):
            agg[(wl, c)].append(float(r.get("gap_energy_frac", 0)))
    rank = sorted(
        [(wl, c, sum(v) / len(v)) for (wl, c), v in agg.items()],
        key=lambda x: x[2],
        reverse=True,
    )
    with open(os.path.join(args.output_dir, "phase4_top2_candidates.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["workload", "concurrency", "gap_energy_frac_mean"])
        for item in rank[:10]:
            w.writerow(item)

    gap_durations_ms = []
    for r in phase3:
        # Re-read events to get gap durations from merged busy windows.
        rd = os.path.join(args.traces_root, r["phase_dir"])
        llm_w, tool_w, _, _ = parse_event_windows(os.path.join(rd, "workload_traces", "event_log.jsonl"))
        busy = merge_intervals(llm_w + tool_w)
        dur = float(r.get("duration_s", 0) or 0)
        cursor = 0.0
        for s, e in busy:
            if s > cursor:
                gap_durations_ms.append((s - cursor) * 1000.0)
            cursor = max(cursor, e)
        if dur > cursor:
            gap_durations_ms.append((dur - cursor) * 1000.0)
    if gap_durations_ms:
        plt.figure(figsize=(7, 4))
        plt.hist(gap_durations_ms, bins=60)
        plt.xscale("log")
        plt.xlabel("Gap duration (ms, log scale)")
        plt.ylabel("Count")
        plt.title("Gap Duration Distribution")
        plt.tight_layout()
        plt.savefig(os.path.join(plots_dir, "gap_duration_histogram.png"), dpi=140)
        plt.close()

    # Phase power breakdown stacked bar by workload/concurrency means.
    agg_phase = defaultdict(lambda: {"llm": [], "tool": [], "gap": []})
    for r in phase3:
        wl, c = r.get("workload"), r.get("concurrency")
        if not isinstance(c, int):
            continue
        k = f"{wl}_c{c}"
        agg_phase[k]["llm"].append(float(r.get("llm_busy_time_s", 0)))
        agg_phase[k]["tool"].append(float(r.get("tool_busy_time_s", 0)))
        agg_phase[k]["gap"].append(float(r.get("gap_time_s", 0)))
    labels = sorted(agg_phase.keys())
    if labels:
        llm_vals = [sum(agg_phase[k]["llm"]) / max(1, len(agg_phase[k]["llm"])) for k in labels]
        tool_vals = [sum(agg_phase[k]["tool"]) / max(1, len(agg_phase[k]["tool"])) for k in labels]
        gap_vals = [sum(agg_phase[k]["gap"]) / max(1, len(agg_phase[k]["gap"])) for k in labels]
        plt.figure(figsize=(max(8, len(labels) * 0.6), 4))
        x = range(len(labels))
        plt.bar(x, llm_vals, label="LLM busy")
        plt.bar(x, tool_vals, bottom=llm_vals, label="Tool busy")
        stacked = [llm_vals[i] + tool_vals[i] for i in range(len(labels))]
        plt.bar(x, gap_vals, bottom=stacked, label="Gap")
        plt.xticks(list(x), labels, rotation=70)
        plt.ylabel("Time (s)")
        plt.title("Phase Power Breakdown (time)")
        plt.legend()
        plt.tight_layout()
        plt.savefig(os.path.join(plots_dir, "phase_power_breakdown.png"), dpi=140)
        plt.close()

    print(f"Wrote {len(rows)} rows to {os.path.join(args.output_dir, 'summary_table.csv')}")


if __name__ == "__main__":
    main()

