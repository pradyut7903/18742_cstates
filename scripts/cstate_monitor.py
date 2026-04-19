#!/usr/bin/env python3
"""Per-core C-state residency sampler using /sys cpuidle counters."""
import time, csv, os, signal, argparse, json

CPUIDLE_BASE = "/sys/devices/system/cpu"

def read_cpuidle():
    """Return dict: cpu -> {state_name: (time_us, usage_count)}"""
    data = {}
    cpu_dirs = sorted(
        [d for d in os.listdir(CPUIDLE_BASE) if d.startswith("cpu") and d[3:].isdigit()],
        key=lambda x: int(x[3:])
    )
    for cpu in cpu_dirs:
        idle_path = os.path.join(CPUIDLE_BASE, cpu, "cpuidle")
        if not os.path.isdir(idle_path):
            continue
        states = {}
        for state in sorted(os.listdir(idle_path)):
            sp = os.path.join(idle_path, state)
            try:
                name  = open(os.path.join(sp, "name")).read().strip()
                t_us  = int(open(os.path.join(sp, "time")).read().strip())
                usage = int(open(os.path.join(sp, "usage")).read().strip())
                states[name] = (t_us, usage)
            except Exception:
                pass
        if states:
            data[cpu] = states
    return data

def snapshot():
    """cpuidle_before/after style snapshot."""
    return read_cpuidle()

def delta_row(prev, now, interval_s, ts, elapsed):
    """Compute per-cpu per-state deltas and return a flat dict."""
    row = {"timestamp_s": round(ts,6), "elapsed_s": round(elapsed,3)}
    all_cpus = sorted(prev.keys(), key=lambda x: int(x[3:]))
    state_names = set()
    for cpu in all_cpus:
        for s in prev[cpu]:
            state_names.add(s)
    state_names = sorted(state_names)
    for cpu in all_cpus:
        n = cpu[3:]  # numeric part
        for s in state_names:
            pt, pu = prev[cpu].get(s, (0,0))
            nt, nu = now[cpu].get(s, (0,0))
            row[f"{cpu}_{s}_delta_us"] = nt - pt
            row[f"{cpu}_{s}_entries"]  = nu - pu
    return row

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--interval_ms", type=float, default=500)
    args = p.parse_args()

    interval = args.interval_ms / 1000.0
    stop = [False]
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
    signal.signal(signal.SIGINT,  lambda *_: stop.__setitem__(0, True))

    prev = read_cpuidle()
    t0   = time.time()
    writer = None

    with open(args.output, "w", newline="") as f:
        while not stop[0]:
            time.sleep(interval)
            now     = read_cpuidle()
            ts      = time.time()
            row     = delta_row(prev, now, interval, ts, ts-t0)
            prev    = now
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writeheader()
            writer.writerow(row)
            f.flush()

if __name__ == "__main__":
    main()
