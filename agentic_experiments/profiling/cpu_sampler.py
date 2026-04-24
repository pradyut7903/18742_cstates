#!/usr/bin/env python3
"""
CPU frequency + utilization sampler.
Reads scaling_cur_freq for all cores and /proc/stat for per-core utilization.
"""
import time, csv, os, signal, argparse

def read_cpu_freqs():
    """Read current frequency (kHz) for all online CPUs."""
    freqs = {}
    base = "/sys/devices/system/cpu"
    for entry in sorted(os.listdir(base)):
        if not entry.startswith("cpu") or not entry[3:].isdigit():
            continue
        freq_file = os.path.join(base, entry, "cpufreq", "scaling_cur_freq")
        if os.path.exists(freq_file):
            try:
                freqs[entry] = int(open(freq_file).read().strip())
            except Exception:
                freqs[entry] = 0
    return freqs

def read_proc_stat():
    """Read /proc/stat and return per-cpu (user, nice, system, idle, iowait, irq, softirq) tuples."""
    stats = {}
    try:
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu") and line[3:4].isdigit():
                    parts = line.split()
                    cpu = parts[0]
                    vals = tuple(int(x) for x in parts[1:8])
                    stats[cpu] = vals
    except Exception:
        pass
    return stats

def compute_util(prev, now):
    """Compute utilization % from two /proc/stat snapshots."""
    utils = {}
    for cpu in prev:
        if cpu not in now:
            continue
        p = prev[cpu]
        n = now[cpu]
        total_prev = sum(p)
        total_now  = sum(n)
        total = total_now - total_prev
        if total <= 0:
            utils[cpu] = 0.0
            continue
        idle_prev = p[3] + p[4]  # idle + iowait
        idle_now  = n[3] + n[4]
        idle = idle_now - idle_prev
        utils[cpu] = round(100.0 * (1.0 - idle / total), 2)
    return utils

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--interval_ms", type=float, default=250)
    args = p.parse_args()

    interval = args.interval_ms / 1000.0
    stop = [False]
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
    signal.signal(signal.SIGINT,  lambda *_: stop.__setitem__(0, True))

    prev_stat = read_proc_stat()
    t0 = time.time()
    writer = None

    with open(args.output, "w", newline="") as f:
        while not stop[0]:
            time.sleep(interval)
            ts = time.time()
            elapsed = ts - t0
            freqs = read_cpu_freqs()
            now_stat = read_proc_stat()
            utils = compute_util(prev_stat, now_stat)
            prev_stat = now_stat

            row = {"timestamp_s": round(ts, 6), "elapsed_s": round(elapsed, 3)}
            for cpu in sorted(freqs.keys(), key=lambda x: int(x[3:])):
                row[f"{cpu}_freq_kHz"] = freqs.get(cpu, 0)
                row[f"{cpu}_util_pct"] = utils.get(cpu, 0.0)

            if writer is None and len(row) > 2:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writeheader()
            if writer:
                writer.writerow(row)
                f.flush()

if __name__ == "__main__":
    main()
