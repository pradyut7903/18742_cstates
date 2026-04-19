#!/usr/bin/env python3
"""Analysis and packaging for EXPERIMENT_NEXT_DATA.md outputs."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


HIST_BINS_US = [0, 50, 100, 150, 200, 276, 400, 600, 1000, 2000, 4000, 8000, 16000, 32000, 64000, 128000]
EDP_FORMULA = "(cpu_w + gpu_w) * duration_s^2"


def safe_float(value: object) -> Optional[float]:
    try:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        txt = str(value).strip().replace("%", "")
        if not txt:
            return None
        return float(txt)
    except Exception:
        return None


def percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lower = math.floor(idx)
    upper = math.ceil(idx)
    if lower == upper:
        return ordered[int(idx)]
    lower_val = ordered[lower]
    upper_val = ordered[upper]
    return lower_val + (upper_val - lower_val) * (idx - lower)


def mean_or_zero(values: Iterable[float]) -> float:
    vals = list(values)
    return statistics.mean(vals) if vals else 0.0


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open() as fh:
        return json.load(fh)


def parse_idle_rows(path: Path) -> List[dict]:
    rows = []
    if not path.exists():
        return rows
    with path.open(newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            dur = safe_float(row.get("duration_us"))
            if dur is None or dur <= 0:
                continue
            event = (row.get("event") or "").strip()
            if event and event != "idle_complete":
                continue
            row["_duration_us"] = dur
            rows.append(row)
    return rows


def write_histogram_csv(durations: List[float], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    counts = [0] * (len(HIST_BINS_US))
    total = len(durations)
    for dur in durations:
        placed = False
        for idx in range(len(HIST_BINS_US) - 1):
            if HIST_BINS_US[idx] <= dur < HIST_BINS_US[idx + 1]:
                counts[idx] += 1
                placed = True
                break
        if not placed:
            counts[-1] += 1
    with out_path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["bin_start_us", "bin_end_us", "count", "fraction"])
        for idx, count in enumerate(counts):
            start = HIST_BINS_US[idx]
            end = HIST_BINS_US[idx + 1] if idx + 1 < len(HIST_BINS_US) else "inf"
            frac = (count / total) if total else 0.0
            writer.writerow([start, end, count, f"{frac:.6f}"])


def idle_summary(rows: List[dict]) -> dict:
    durations = [float(r["_duration_us"]) for r in rows]
    total = len(rows)
    state_counts: Dict[str, int] = {}
    for row in rows:
        state = (row.get("state_name") or "UNKNOWN").strip() or "UNKNOWN"
        state_counts[state] = state_counts.get(state, 0) + 1

    def pct_matching(predicate) -> float:
        if not total:
            return 0.0
        return round(sum(1 for value in durations if predicate(value)) / total * 100.0, 3)

    def state_pct(name: str) -> float:
        if not total:
            return 0.0
        return round(state_counts.get(name, 0) / total * 100.0, 3)

    return {
        "events": total,
        "pct_lt_276us": pct_matching(lambda x: x < 276),
        "pct_276_4000us": pct_matching(lambda x: 276 <= x <= 4000),
        "pct_gt_4000us": pct_matching(lambda x: x > 4000),
        "median_us": round(percentile(durations, 0.5), 3) if durations else 0.0,
        "p90_us": round(percentile(durations, 0.9), 3) if durations else 0.0,
        "p99_us": round(percentile(durations, 0.99), 3) if durations else 0.0,
        "c6_event_pct": state_pct("C6"),
        "c1e_event_pct": state_pct("C1E"),
        "c1_event_pct": state_pct("C1"),
        "poll_event_pct": state_pct("POLL"),
    }


def oracle_gap(rows: List[dict]) -> dict:
    total = len(rows)
    if not total:
        return {"events": 0, "shallow_miss_rate": 0.0, "deep_mistake_rate": 0.0, "ambiguous_fraction": 0.0}
    shallow_miss = 0
    deep_mistake = 0
    ambiguous = 0
    for row in rows:
        dur = float(row["_duration_us"])
        state = (row.get("state_name") or "").strip()
        if dur >= 600:
            if state != "C6":
                shallow_miss += 1
        elif dur < 276:
            if state == "C6":
                deep_mistake += 1
        else:
            ambiguous += 1
    return {
        "events": total,
        "shallow_miss_rate": round(shallow_miss / total * 100.0, 3),
        "deep_mistake_rate": round(deep_mistake / total * 100.0, 3),
        "ambiguous_fraction": round(ambiguous / total * 100.0, 3),
    }


def write_per_core_c6(path: Path, out_path: Path) -> None:
    rows = parse_idle_rows(path)
    by_cpu: Dict[str, Dict[str, int]] = {}
    for row in rows:
        cpu = str(row.get("cpu", "unknown"))
        slot = by_cpu.setdefault(cpu, {"events": 0, "c6_events": 0})
        slot["events"] += 1
        if (row.get("state_name") or "").strip() == "C6":
            slot["c6_events"] += 1
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["cpu", "events", "c6_events", "c6_event_pct"])
        for cpu in sorted(by_cpu, key=lambda x: (x == "unknown", int(x) if x.isdigit() else x)):
            events = by_cpu[cpu]["events"]
            c6_events = by_cpu[cpu]["c6_events"]
            pct = (c6_events / events * 100.0) if events else 0.0
            writer.writerow([cpu, events, c6_events, f"{pct:.3f}"])


def parse_rapl_mean(path: Path) -> Tuple[float, float, float]:
    pkg0 = []
    pkg1 = []
    if not path.exists():
        return 0.0, 0.0, 0.0
    with path.open(newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            p0 = 0.0
            p1 = 0.0
            seen0 = False
            seen1 = False
            for key, value in row.items():
                val = safe_float(value)
                if val is None or "dram" in key.lower():
                    continue
                key_l = key.lower()
                if "package-0" in key_l or "package_0" in key_l or "pkg0" in key_l:
                    p0 += val
                    seen0 = True
                elif "package-1" in key_l or "package_1" in key_l or "pkg1" in key_l:
                    p1 += val
                    seen1 = True
            if seen0:
                pkg0.append(p0)
            if seen1:
                pkg1.append(p1)
    m0 = mean_or_zero(pkg0)
    m1 = mean_or_zero(pkg1)
    return m0, m1, m0 + m1


def parse_gpu_mean(path: Path) -> float:
    if not path.exists():
        return 0.0
    vals = []
    with path.open(newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            val = safe_float(row.get("gpu0_power_W"))
            if val is not None:
                vals.append(val)
    return mean_or_zero(vals)


def parse_duration(path: Path) -> float:
    meta = read_json(path)
    return safe_float(meta.get("train_duration_s")) or 0.0


def parse_memtier_metrics(log_text: str) -> dict:
    metrics: Dict[str, object] = {"primary_metric_name": "ops_per_sec", "primary_metric_direction": "higher_is_better"}
    total_match = re.search(r"Totals\s+([0-9.]+)\s+Ops/sec", log_text, re.IGNORECASE)
    if not total_match:
        total_match = re.search(r"throughput\s+([0-9.]+)\s+ops/sec", log_text, re.IGNORECASE)
    if total_match:
        metrics["ops_per_sec"] = float(total_match.group(1))
    for label in ("p50", "p90", "p95", "p99", "p999"):
        match = re.search(rf"{label}\s*(?:latency)?\s*[:=]\s*([0-9.]+)", log_text, re.IGNORECASE)
        if match:
            metrics[f"{label}_ms"] = float(match.group(1))
    if "p99_ms" not in metrics:
        match = re.search(r"99(?:\.0+)?%\s*<=\s*([0-9.]+)", log_text, re.IGNORECASE)
        if match:
            metrics["p99_ms"] = float(match.group(1))
    return metrics


def parse_dlrm_metrics(run_dir: Path) -> dict:
    summary = read_json(run_dir / "dlrm_output" / "dlrm_summary.json")
    metrics: Dict[str, object] = {"primary_metric_name": "throughput_qps", "primary_metric_direction": "higher_is_better"}
    for key in ("throughput_qps", "mean_latency_ms", "p50_latency_ms", "p99_latency_ms"):
        val = safe_float(summary.get(key))
        if val is not None:
            metrics[key] = val
    return metrics


def parse_whisper_metrics(log_text: str, run_dir: Path) -> dict:
    metrics: Dict[str, object] = {"primary_metric_name": "mean_chunk_ms", "primary_metric_direction": "lower_is_better"}
    for json_name in ("whisper_summary.json", "summary.json"):
        summary = read_json(run_dir / "whisper_output" / json_name)
        if summary:
            val = safe_float(summary.get("mean_chunk_ms") or summary.get("mean_latency_ms"))
            if val is not None:
                metrics["mean_chunk_ms"] = val
                return metrics
    match = re.search(r"mean(?:_chunk)?(?: latency)?[ =:]+([0-9.]+)\s*ms", log_text, re.IGNORECASE)
    if match:
        metrics["mean_chunk_ms"] = float(match.group(1))
    return metrics


def parse_yolo_metrics(log_text: str, run_dir: Path) -> dict:
    metrics: Dict[str, object] = {"primary_metric_name": "fps", "primary_metric_direction": "higher_is_better"}
    for json_name in ("yolo_summary.json", "summary.json"):
        summary = read_json(run_dir / "yolo_output" / json_name)
        if summary:
            fps = safe_float(summary.get("fps"))
            lat = safe_float(summary.get("mean_latency_ms"))
            if fps is not None:
                metrics["fps"] = fps
            if lat is not None:
                metrics["mean_latency_ms"] = lat
            if metrics.get("fps") is not None:
                return metrics
    match = re.search(r"FPS[ =:]+([0-9.]+)", log_text, re.IGNORECASE)
    if match:
        metrics["fps"] = float(match.group(1))
    match = re.search(r"mean(?:_lat(?:ency)?)?[ =:]+([0-9.]+)\s*ms", log_text, re.IGNORECASE)
    if match:
        metrics["mean_latency_ms"] = float(match.group(1))
    return metrics


def parse_augment_metrics(log_text: str, run_dir: Path) -> dict:
    metrics: Dict[str, object] = {"primary_metric_name": "final_avg_loss", "primary_metric_direction": "lower_is_better"}
    for json_name in ("augment_summary.json", "summary.json"):
        summary = read_json(run_dir / "aug_output" / json_name)
        if summary:
            val = safe_float(summary.get("final_avg_loss") or summary.get("avg_loss"))
            if val is not None:
                metrics["final_avg_loss"] = val
                return metrics
    matches = re.findall(r"avg_loss[ =:]+([0-9.]+)", log_text, re.IGNORECASE)
    if matches:
        metrics["final_avg_loss"] = float(matches[-1])
    return metrics


def parse_rl_metrics(log_text: str, run_dir: Path) -> dict:
    metrics: Dict[str, object] = {"primary_metric_name": "duration_s", "primary_metric_direction": "lower_is_better"}
    summary = read_json(run_dir / "rl_output" / "rl_summary.json")
    if summary:
        steps_per_s = safe_float(summary.get("steps_per_second"))
        if steps_per_s is not None:
            metrics["steps_per_second"] = steps_per_s
            metrics["primary_metric_name"] = "steps_per_second"
            metrics["primary_metric_direction"] = "higher_is_better"
    if "steps_per_second" not in metrics:
        match = re.search(r"steps(?:/| per )s(?:ec(?:ond)?)?[ =:]+([0-9.]+)", log_text, re.IGNORECASE)
        if match:
            metrics["steps_per_second"] = float(match.group(1))
            metrics["primary_metric_name"] = "steps_per_second"
            metrics["primary_metric_direction"] = "higher_is_better"
    return metrics


def parse_run_metrics(workload: str, run_dir: Path) -> dict:
    log_text = ""
    log_path = run_dir / "training_output.log"
    if log_path.exists():
        log_text = log_path.read_text(errors="ignore")
    if workload in ("memcached", "redis"):
        return parse_memtier_metrics(log_text)
    if workload == "dlrm":
        return parse_dlrm_metrics(run_dir)
    if workload == "whisper":
        return parse_whisper_metrics(log_text, run_dir)
    if workload == "yolo":
        return parse_yolo_metrics(log_text, run_dir)
    if workload == "augment":
        return parse_augment_metrics(log_text, run_dir)
    if workload == "rl":
        return parse_rl_metrics(log_text, run_dir)
    return {}


def build_run_row(workload: str, experiment: str, condition: str, run_dir: Path) -> dict:
    pkg0_w, pkg1_w, cpu_w = parse_rapl_mean(run_dir / "rapl_trace.csv")
    gpu_w = parse_gpu_mean(run_dir / "gpu_trace.csv")
    duration_s = parse_duration(run_dir / "run_metadata.json")
    idle_rows = parse_idle_rows(run_dir / "idle_events.csv")
    idle = idle_summary(idle_rows)
    metrics = parse_run_metrics(workload, run_dir)
    row = {
        "workload": workload,
        "experiment": experiment,
        "condition": condition,
        "path": str(run_dir),
        "cpu_pkg0_w": round(pkg0_w, 3),
        "cpu_pkg1_w": round(pkg1_w, 3),
        "cpu_w": round(cpu_w, 3),
        "gpu_w": round(gpu_w, 3),
        "duration_s": round(duration_s, 3),
        "sys_edp": round((cpu_w + gpu_w) * (duration_s ** 2), 3),
        "c6_event_pct": idle.get("c6_event_pct", 0.0),
        "edp_formula": EDP_FORMULA,
    }
    row.update(metrics)
    return row


def write_csv(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    fieldnames: List[str] = []
    for row in rows:
        for key in row.keys():
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def find_existing_run(results_root: Path, candidates: List[str]) -> Optional[Path]:
    for candidate in candidates:
        path = results_root / candidate
        if path.exists():
            return path
    return None


def perf_delta(off_row: dict, on_row: dict) -> Optional[float]:
    metric = on_row.get("primary_metric_name") or off_row.get("primary_metric_name")
    if not metric:
        return None
    on_val = safe_float(on_row.get(metric))
    off_val = safe_float(off_row.get(metric))
    if on_val is None or off_val is None or off_val == 0:
        return None
    direction = on_row.get("primary_metric_direction") or off_row.get("primary_metric_direction")
    if direction == "lower_is_better":
        return round((off_val - on_val) / off_val * 100.0, 3)
    return round((on_val - off_val) / off_val * 100.0, 3)


def generate_analysis(results_root: Path, next_root: Path) -> None:
    analysis_dir = next_root / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)

    idle_targets = {
        "memcached": find_existing_run(results_root, ["e_memcached/c6on"]),
        "redis": find_existing_run(results_root, ["e_redis/c6on"]),
        "dlrm": find_existing_run(results_root, ["e_pstate_dlrm/default_c6on", "e_dlrm_batch1/c6on"]),
    }

    idle_compare = {}
    for workload, run_dir in idle_targets.items():
        if not run_dir:
            continue
        rows = parse_idle_rows(run_dir / "idle_events.csv")
        durations = [float(r["_duration_us"]) for r in rows]
        write_histogram_csv(durations, analysis_dir / f"idle_hist_{workload}_c6on.csv")
        idle_compare[workload] = idle_summary(rows)
    (analysis_dir / "idle_compare_summary.json").write_text(json.dumps(idle_compare, indent=2))

    mem_rows = parse_idle_rows((idle_targets.get("memcached") or Path("/nonexistent")) / "idle_events.csv")
    dlrm_rows = parse_idle_rows((idle_targets.get("dlrm") or Path("/nonexistent")) / "idle_events.csv")
    oracle = {"memcached_c6on": oracle_gap(mem_rows), "dlrm_c6on_reference": oracle_gap(dlrm_rows)}
    (analysis_dir / "memcached_oracle_gap.json").write_text(json.dumps(oracle, indent=2))

    if idle_targets.get("memcached"):
        write_per_core_c6(idle_targets["memcached"] / "idle_events.csv", analysis_dir / "memcached_per_core_c6.csv")

    pair_specs = [
        ("memcached", "e_memcached", "c6off", "c6on"),
        ("redis", "e_redis", "c6off", "c6on"),
        ("whisper", "e_whisper", "c6off", "c6on"),
        ("yolo", "e_yolo", "c6off", "c6on"),
        ("augment", "e_augment", "c6off", "c6on"),
        ("dlrm", "e_pstate_dlrm", "default_c6off", "default_c6on"),
        ("rl", "e_pstate_rl", "default_c6off", "default_c6on"),
    ]

    unified_rows: List[dict] = []
    master_rows: List[dict] = []
    for workload, experiment, off_cond, on_cond in pair_specs:
        off_dir = results_root / experiment / off_cond
        on_dir = results_root / experiment / on_cond
        if not off_dir.exists() or not on_dir.exists():
            continue
        off_row = build_run_row(workload, experiment, off_cond, off_dir)
        on_row = build_run_row(workload, experiment, on_cond, on_dir)
        unified_rows.extend([off_row, on_row])
        delta = perf_delta(off_row, on_row)
        edp_off = safe_float(off_row.get("sys_edp"))
        edp_on = safe_float(on_row.get("sys_edp"))
        edp_delta = None
        if edp_off not in (None, 0) and edp_on is not None:
            edp_delta = round((edp_off - edp_on) / edp_off * 100.0, 3)
        master_rows.append(
            {
                "name": workload,
                "c6_on_residency_pct": on_row.get("c6_event_pct"),
                "idle_hist_bins_url": f"analysis/idle_hist_{workload}_c6on.csv" if workload in idle_compare else None,
                "shallow_miss_rate": oracle["memcached_c6on"]["shallow_miss_rate"] if workload == "memcached" else None,
                "edp_off": edp_off,
                "edp_on": edp_on,
                "edp_reduction_pct": edp_delta,
                "perf_delta_pct": delta,
                "primary_metric_name": on_row.get("primary_metric_name"),
                "primary_metric_direction": on_row.get("primary_metric_direction"),
            }
        )

    write_csv(analysis_dir / "unified_edp_table.csv", unified_rows)
    (analysis_dir / "unified_edp_table.json").write_text(json.dumps({"formula": EDP_FORMULA, "rows": unified_rows}, indent=2))
    (analysis_dir / "master_figure_data.json").write_text(json.dumps({"workloads": master_rows}, indent=2))

    irq_rows = []
    irq_paths = {
        "control": next_root / "memcached_irq" / "control" / "idle_events.csv",
        "steered": next_root / "memcached_irq" / "steered" / "idle_events.csv",
    }
    for label, path in irq_paths.items():
        if path.exists():
            out_path = analysis_dir / f"memcached_irq_{label}_per_core_c6.csv"
            write_per_core_c6(path, out_path)
            irq_rows.append(f"- `{label}` per-core C6: {out_path.name}")

    stress_rows = []
    sweep_root = next_root / "dlrm_stress_sweep"
    if sweep_root.exists():
        for run_dir in sorted(p for p in sweep_root.iterdir() if p.is_dir() and p.name.startswith("stress_cpu_")):
            cpu_workers = int(run_dir.name.rsplit("_", 1)[-1])
            row = build_run_row("dlrm", "e_next/dlrm_stress_sweep", run_dir.name, run_dir)
            row["stress_cpu_workers"] = cpu_workers
            stress_rows.append(row)
        write_csv(sweep_root / "summary.csv", stress_rows)

    readme_lines = ["# e_next analysis summary", "", "## Idle distributions"]
    for workload, summary in idle_compare.items():
        readme_lines.append(
            f"- {workload}: C6={summary['c6_event_pct']:.2f}%, <276us={summary['pct_lt_276us']:.2f}%, p99={summary['p99_us']:.1f}us"
        )
    readme_lines.extend(
        [
            "",
            "## Oracle gap",
            f"- Memcached shallow miss rate: {oracle['memcached_c6on']['shallow_miss_rate']:.2f}%",
            f"- DLRM shallow miss rate: {oracle['dlrm_c6on_reference']['shallow_miss_rate']:.2f}%",
            "",
            "## Unified EDP",
            f"- Formula: `{EDP_FORMULA}`",
            f"- Rows written: {len(unified_rows)}",
        ]
    )
    if irq_rows:
        readme_lines.extend(["", "## IRQ experiment artifacts", *irq_rows])
    if stress_rows:
        readme_lines.extend(["", "## Stress sweep", f"- Summary rows: {len(stress_rows)}"])
    (analysis_dir / "README.md").write_text("\n".join(readme_lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-root", required=True)
    parser.add_argument("--next-root", required=True)
    args = parser.parse_args()

    generate_analysis(Path(args.results_root), Path(args.next_root))


if __name__ == "__main__":
    main()
