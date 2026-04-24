#!/usr/bin/env python3
"""RAPL power sampler - reads package and DRAM power via /sys/class/powercap."""
import time, csv, os, sys, signal, argparse

def read_rapl():
    base = "/sys/class/powercap"
    data = {}
    if not os.path.exists(base):
        return data
    for entry in os.listdir(base):
        path = os.path.join(base, entry)
        name_f = os.path.join(path, "name")
        energy_f = os.path.join(path, "energy_uj")
        if not os.path.exists(name_f) or not os.path.exists(energy_f):
            continue
        try:
            name = open(name_f).read().strip()
            uj = int(open(energy_f).read().strip())
            data[f"{name}_{entry}"] = uj
        except Exception:
            pass
    return data

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--interval_ms", type=float, default=250)
    args = p.parse_args()

    interval = args.interval_ms / 1000.0
    stop = [False]
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__(0, True))
    signal.signal(signal.SIGINT,  lambda *_: stop.__setitem__(0, True))

    prev = read_rapl()
    t0   = time.time()
    writer = None

    with open(args.output, "w", newline="") as f:
        while not stop[0]:
            time.sleep(interval)
            now     = read_rapl()
            ts      = time.time()
            elapsed = ts - t0
            row = {"timestamp_s": round(ts, 6), "elapsed_s": round(elapsed, 3)}
            for k in now:
                if k in prev:
                    delta_uj = now[k] - prev[k]
                    if delta_uj < 0:
                        delta_uj += 2**32   # counter wrap
                    row[f"power_W_{k}"] = round(delta_uj / 1e6 / interval, 3)
            prev = now
            if writer is None and len(row) > 2:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writeheader()
            if writer:
                writer.writerow(row)
                f.flush()

if __name__ == "__main__":
    main()
