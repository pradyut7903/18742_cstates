#!/usr/bin/env python3
"""GPU power/util sampler using nvidia-smi."""
import time, csv, subprocess, signal, argparse, os

def query_gpu():
    fields = "timestamp,power.draw,utilization.gpu,utilization.memory,clocks.sm,clocks.mem,temperature.gpu,pstate"
    try:
        out = subprocess.check_output(
            ["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL
        ).decode().strip()
        vals = [v.strip() for v in out.split(",")]
        return vals
    except Exception:
        return None

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--interval_ms", type=float, default=500)
    args = p.parse_args()

    interval = args.interval_ms / 1000.0
    stop = [False]
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
    signal.signal(signal.SIGINT,  lambda *_: stop.__setitem__(0, True))

    headers = ["timestamp_s","elapsed_s","gpu0_power_W","gpu0_util_pct","gpu0_mem_util_pct",
               "gpu0_sm_clock_MHz","gpu0_mem_clock_MHz","gpu0_temp_C","gpu0_pstate"]
    t0 = time.time()

    with open(args.output, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        while not stop[0]:
            vals = query_gpu()
            ts = time.time()
            if vals and len(vals) >= 7:
                writer.writerow([round(ts,6), round(ts-t0,6)] + vals[1:])
                f.flush()
            time.sleep(interval)

if __name__ == "__main__":
    main()
