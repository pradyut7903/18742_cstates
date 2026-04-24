#!/usr/bin/env python3
"""GPU power/util/memory sampler using nvidia-smi. Captures ALL GPUs."""
import time, csv, subprocess, signal, argparse, os

def query_all_gpus():
    fields = ("index,power.draw,utilization.gpu,utilization.memory,"
              "clocks.sm,clocks.mem,temperature.gpu,pstate,"
              "memory.used,memory.total,pcie.link.gen.current,pcie.link.width.current")
    try:
        out = subprocess.check_output(
            ["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL
        ).decode().strip()
        rows = []
        for line in out.splitlines():
            vals = [v.strip() for v in line.split(",")]
            rows.append(vals)
        return rows
    except Exception:
        return []

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--interval_ms", type=float, default=50)
    p.add_argument("--fast", action="store_true", help="Use 20ms sampling interval")
    args = p.parse_args()

    interval_ms = 20.0 if args.fast else float(args.interval_ms)
    interval = interval_ms / 1000.0
    stop = [False]
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
    signal.signal(signal.SIGINT,  lambda *_: stop.__setitem__(0, True))

    headers = ["timestamp_s", "elapsed_s", "gpu_idx",
               "power_W", "util_pct", "mem_util_pct",
               "sm_clock_MHz", "mem_clock_MHz", "temp_C", "pstate",
               "mem_used_MiB", "mem_total_MiB",
               "pcie_gen", "pcie_width"]
    t0 = time.time()

    with open(args.output, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        while not stop[0]:
            rows = query_all_gpus()
            ts = time.time()
            elapsed = round(ts - t0, 6)
            for vals in rows:
                if len(vals) >= 12:
                    writer.writerow([round(ts, 6), elapsed] + vals)
            f.flush()
            time.sleep(interval)

if __name__ == "__main__":
    main()
