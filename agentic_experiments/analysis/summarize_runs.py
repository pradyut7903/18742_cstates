#!/usr/bin/env python3
"""
Summarize agentic workload experiment results.

Reads all trace directories and produces:
  - summary_table.csv: per-run metrics (latency, energy, C-state residency)
  - cstate_summary.csv: C-state residency averaged across trials
  - event_log_analysis.csv: per-workload LLM/tool call breakdowns

Usage:
  python3 analysis/summarize_runs.py --traces_dir traces/ --output analysis/results/
"""
import os, json, csv, argparse, glob
from collections import defaultdict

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

def parse_metadata(trace_dir):
    meta_path = os.path.join(trace_dir, "run_metadata.json")
    if not os.path.exists(meta_path):
        return {}
    with open(meta_path) as f:
        return json.load(f)

def parse_cpuidle_delta(before_path, after_path):
    """Compute total time_us per state across all CPUs between before/after snapshots."""
    if not (os.path.exists(before_path) and os.path.exists(after_path)):
        return {}
    with open(before_path) as f:
        before = json.load(f)
    with open(after_path) as f:
        after = json.load(f)

    totals = defaultdict(int)
    counts = defaultdict(int)
    for cpu in before:
        if cpu not in after:
            continue
        for state_key, bval in before[cpu].items():
            aval = after[cpu].get(state_key)
            if aval is None:
                continue
            name = bval.get("name", state_key)
            delta_us = aval["time_us"] - bval["time_us"]
            if delta_us < 0:
                delta_us = 0
            totals[name] += delta_us
            counts[name] += aval["usage"] - bval["usage"]
    return {"time_us": dict(totals), "count": dict(counts)}

def parse_rapl_energy(rapl_csv):
    """Sum total energy from RAPL trace (power_W × interval = energy)."""
    if not os.path.exists(rapl_csv):
        return {}
    energy = defaultdict(float)
    try:
        with open(rapl_csv) as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        if not rows:
            return {}
        # interval estimate from timestamps
        if len(rows) > 1:
            try:
                interval = float(rows[1]["elapsed_s"]) - float(rows[0]["elapsed_s"])
            except Exception:
                interval = 0.25
        else:
            interval = 0.25
        for row in rows:
            for k, v in row.items():
                if k.startswith("power_W_"):
                    try:
                        energy[k] += float(v) * interval
                    except Exception:
                        pass
    except Exception:
        pass
    return dict(energy)

def parse_gpu_summary(gpu_csv):
    """Compute average and max GPU utilization and power."""
    if not os.path.exists(gpu_csv):
        return {}
    util_vals, power_vals = [], []
    per_gpu = defaultdict(lambda: {"util": [], "power": [], "sm_clock": [], "mem_clock": []})
    try:
        with open(gpu_csv) as f:
            reader = csv.DictReader(f)
            for row in reader:
                gpu_idx = str(row.get("gpu_idx", "")).strip()
                try:
                    util = float(row.get("util_pct", 0))
                    util_vals.append(util)
                    if gpu_idx != "":
                        per_gpu[gpu_idx]["util"].append(util)
                except Exception:
                    pass
                try:
                    power = float(row.get("power_W", 0))
                    power_vals.append(power)
                    if gpu_idx != "":
                        per_gpu[gpu_idx]["power"].append(power)
                except Exception:
                    pass
                try:
                    sm_clock = float(row.get("sm_clock_MHz", 0))
                    if gpu_idx != "":
                        per_gpu[gpu_idx]["sm_clock"].append(sm_clock)
                except Exception:
                    pass
                try:
                    mem_clock = float(row.get("mem_clock_MHz", 0))
                    if gpu_idx != "":
                        per_gpu[gpu_idx]["mem_clock"].append(mem_clock)
                except Exception:
                    pass
    except Exception:
        pass
    if not util_vals:
        return {}
    result = {
        "gpu_util_avg_pct": round(sum(util_vals)/len(util_vals), 2),
        "gpu_util_max_pct": round(max(util_vals), 2),
        "gpu_idle_pct":     round(100 * sum(1 for u in util_vals if u < 5) / len(util_vals), 1),
    }
    if power_vals:
        result["gpu_power_avg_W"] = round(sum(power_vals)/len(power_vals), 2)
        result["gpu_power_max_W"] = round(max(power_vals), 2)
        result["gpu_power_p50_W"] = round(percentile(power_vals, 50), 2)
        result["gpu_power_p95_W"] = round(percentile(power_vals, 95), 2)
    for gpu_idx in sorted(per_gpu.keys(), key=lambda x: int(x) if x.isdigit() else x):
        pref = f"gpu{gpu_idx}"
        pvals = per_gpu[gpu_idx]["power"]
        if pvals:
            result[f"{pref}_power_avg_W"] = round(sum(pvals) / len(pvals), 2)
            result[f"{pref}_power_p50_W"] = round(percentile(pvals, 50), 2)
            result[f"{pref}_power_p95_W"] = round(percentile(pvals, 95), 2)
        uvals = per_gpu[gpu_idx]["util"]
        if uvals:
            result[f"{pref}_util_avg_pct"] = round(sum(uvals) / len(uvals), 2)
        smvals = per_gpu[gpu_idx]["sm_clock"]
        if smvals:
            result[f"{pref}_sm_clock_avg_MHz"] = round(sum(smvals) / len(smvals), 2)
        mvals = per_gpu[gpu_idx]["mem_clock"]
        if mvals:
            result[f"{pref}_mem_clock_avg_MHz"] = round(sum(mvals) / len(mvals), 2)
    return result

def parse_event_log(workload_traces_dir):
    """Parse event_log.jsonl for agent-level metrics."""
    log_path = os.path.join(workload_traces_dir, "event_log.jsonl")
    if not os.path.exists(log_path):
        return {}
    llm_events, tool_events = [], []
    try:
        with open(log_path) as f:
            for line in f:
                try:
                    entry = json.loads(line.strip())
                    if entry.get("type") == "llm":
                        llm_events.append(entry)
                    elif entry.get("type") == "tool":
                        tool_events.append(entry)
                except Exception:
                    pass
    except Exception:
        pass

    result = {}
    if llm_events:
        durs = [e.get("duration_s", 0) for e in llm_events]
        in_toks = [e.get("input_tokens", 0) for e in llm_events]
        out_toks = [e.get("output_tokens", 0) for e in llm_events]
        result.update({
            "llm_calls": len(llm_events),
            "llm_avg_duration_s": round(sum(durs)/len(durs), 4),
            "llm_max_duration_s": round(max(durs), 4),
            "llm_avg_input_tokens": round(sum(in_toks)/len(in_toks), 1),
            "llm_avg_output_tokens": round(sum(out_toks)/len(out_toks), 1),
            "llm_total_input_tokens": sum(in_toks),
            "llm_total_output_tokens": sum(out_toks),
        })
    if tool_events:
        durs = [e.get("duration_s", 0) for e in tool_events]
        result.update({
            "tool_calls": len(tool_events),
            "tool_avg_duration_s": round(sum(durs)/len(durs), 4),
            "tool_max_duration_s": round(max(durs), 4),
        })
    if llm_events and tool_events:
        total_llm = sum(e.get("duration_s", 0) for e in llm_events)
        total_tool = sum(e.get("duration_s", 0) for e in tool_events)
        total = total_llm + total_tool
        result["llm_pct_of_active_time"] = round(100 * total_llm / max(total, 1e-9), 1)
        result["tool_pct_of_active_time"] = round(100 * total_tool / max(total, 1e-9), 1)
    return result

def parse_memory_summary(memory_csv):
    """Peak and average system memory used."""
    if not os.path.exists(memory_csv):
        return {}
    used_vals = []
    try:
        with open(memory_csv) as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    used_vals.append(int(row.get("sys_used_kB", 0)))
                except Exception:
                    pass
    except Exception:
        pass
    if not used_vals:
        return {}
    avg = sum(used_vals) / len(used_vals)
    peak = max(used_vals)
    return {
        "mem_used_avg_GB": round(avg / 1e6, 3),
        "mem_used_peak_GB": round(peak / 1e6, 3),
        "mem_peak_to_avg_ratio": round(peak / max(avg, 1), 2),
    }

def find_trace_dirs(traces_root):
    """Find all valid trace directories (those with run_metadata.json)."""
    dirs = []
    for entry in sorted(os.listdir(traces_root)):
        path = os.path.join(traces_root, entry)
        if os.path.isdir(path) and os.path.exists(os.path.join(path, "run_metadata.json")):
            dirs.append(path)
    return dirs

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--traces_dir", default="traces/")
    p.add_argument("--output",     default="analysis/results/")
    args = p.parse_args()

    os.makedirs(args.output, exist_ok=True)

    trace_dirs = find_trace_dirs(args.traces_dir)
    if not trace_dirs:
        print(f"No trace directories found in {args.traces_dir}")
        return

    print(f"Found {len(trace_dirs)} trace directories")
    rows = []

    for td in trace_dirs:
        run_name = os.path.basename(td)
        print(f"  Processing: {run_name}")

        meta = parse_metadata(td)
        row = {
            "run_name": run_name,
            "workload": meta.get("workload_tag", ""),
            "cstate_config": meta.get("cstate_config", ""),
            "duration_s": meta.get("duration_s", ""),
            "returncode": meta.get("returncode", ""),
        }

        # C-state residency
        cstate_data = parse_cpuidle_delta(
            os.path.join(td, "cpuidle_before.json"),
            os.path.join(td, "cpuidle_after.json")
        )
        if cstate_data:
            time_totals = cstate_data.get("time_us", {})
            total_time = max(sum(time_totals.values()), 1)
            for state, t in time_totals.items():
                row[f"cstate_{state}_residency_pct"] = round(100 * t / total_time, 2)
            for state, c in cstate_data.get("count", {}).items():
                row[f"cstate_{state}_entries"] = c

        # Energy
        rapl = parse_rapl_energy(os.path.join(td, "rapl_trace.csv"))
        for k, v in rapl.items():
            row[f"energy_{k}"] = round(v, 3)

        # GPU
        gpu = parse_gpu_summary(os.path.join(td, "gpu_trace.csv"))
        row.update(gpu)

        # Memory
        mem = parse_memory_summary(os.path.join(td, "memory_trace.csv"))
        row.update(mem)

        # Agent event log
        wl_traces = os.path.join(td, "workload_traces")
        events = parse_event_log(wl_traces)
        row.update(events)

        rows.append(row)

    # Write summary CSV
    if rows:
        all_keys = []
        for r in rows:
            for k in r:
                if k not in all_keys:
                    all_keys.append(k)
        out_csv = os.path.join(args.output, "summary_table.csv")
        with open(out_csv, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=all_keys, extrasaction="ignore")
            writer.writeheader()
            for r in rows:
                writer.writerow({k: r.get(k, "") for k in all_keys})
        print(f"\nSummary table -> {out_csv}")

    # Print quick overview
    print("\n=== Quick Summary ===")
    print(f"{'Run':<40} {'Duration':>10} {'GPU Idle':>10} {'C6 Resid':>10}")
    print("-" * 72)
    for r in rows:
        print(f"{r['run_name']:<40} "
              f"{str(r.get('duration_s','?')):>10} "
              f"{str(r.get('gpu_idle_pct','?')):>9}% "
              f"{str(r.get('cstate_C6_residency_pct',r.get('cstate_POLL_residency_pct','?'))):>9}%")

if __name__ == "__main__":
    main()
