#!/usr/bin/env python3
"""
Memory sampler: reads per-process RSS/VSZ and system-wide /proc/meminfo.
Also reads pidstat-style info from /proc/<pid>/status if --pid given.
"""
import time, csv, os, signal, argparse, subprocess

def read_meminfo():
    """Read /proc/meminfo, return dict of key->kB values."""
    info = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    key = parts[0].rstrip(":")
                    try:
                        info[key] = int(parts[1])
                    except ValueError:
                        pass
    except Exception:
        pass
    return info

def read_pid_mem(pid):
    """Read VmRSS and VmPeak from /proc/<pid>/status."""
    info = {}
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith(("VmRSS:", "VmPeak:", "VmSize:", "VmSwap:")):
                    parts = line.split()
                    info[parts[0].rstrip(":")] = int(parts[1])  # kB
    except Exception:
        pass
    return info

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--interval_ms", type=float, default=1000)
    p.add_argument("--pid", type=int, default=None, help="Specific PID to track")
    args = p.parse_args()

    interval = args.interval_ms / 1000.0
    stop = [False]
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
    signal.signal(signal.SIGINT,  lambda *_: stop.__setitem__(0, True))

    t0 = time.time()
    writer = None

    # Keys from /proc/meminfo we care about
    MEM_KEYS = ["MemTotal", "MemFree", "MemAvailable", "Cached", "Buffers",
                "SwapTotal", "SwapFree", "Dirty", "Writeback"]

    with open(args.output, "w", newline="") as f:
        while not stop[0]:
            time.sleep(interval)
            ts = time.time()
            elapsed = ts - t0

            meminfo = read_meminfo()
            row = {"timestamp_s": round(ts, 6), "elapsed_s": round(elapsed, 3)}
            for k in MEM_KEYS:
                row[f"sys_{k}_kB"] = meminfo.get(k, 0)
            row["sys_used_kB"] = meminfo.get("MemTotal", 0) - meminfo.get("MemAvailable", 0)

            if args.pid:
                pid_info = read_pid_mem(args.pid)
                for k, v in pid_info.items():
                    row[f"pid_{k}_kB"] = v

            if writer is None:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writeheader()
            writer.writerow(row)
            f.flush()

if __name__ == "__main__":
    main()
