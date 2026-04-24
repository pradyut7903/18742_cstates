#!/usr/bin/env python3
"""
Ftrace-based CPU idle event sampler. Copied from scripts/ftrace_sampler.py.
"""
import subprocess, os, signal, time, csv, re, argparse, sys, json

def cpuidle_snapshot(path):
    base = "/sys/devices/system/cpu"
    snap = {}
    for cpu in sorted(os.listdir(base),
                      key=lambda x: int(x[3:]) if x.startswith("cpu") and x[3:].isdigit() else -1):
        if not cpu.startswith("cpu") or not cpu[3:].isdigit():
            continue
        idle = os.path.join(base, cpu, "cpuidle")
        if not os.path.isdir(idle):
            continue
        snap[cpu] = {}
        for state in sorted(os.listdir(idle)):
            sp = os.path.join(idle, state)
            try:
                nm  = open(os.path.join(sp,"name")).read().strip()
                t   = int(open(os.path.join(sp,"time")).read().strip())
                u   = int(open(os.path.join(sp,"usage")).read().strip())
                dis = open(os.path.join(sp,"disable")).read().strip()
                snap[cpu][state] = {"name":nm,"time_us":t,"usage":u,"disable":dis}
            except Exception:
                pass
    with open(path,"w") as f:
        json.dump(snap, f, indent=2)

def parse_ftrace_report(report_path, csv_path):
    """Parse trace-cmd report output to extract idle events."""
    enter_times = {}
    rows = []
    state_map = {"0":"POLL","1":"C1","2":"C1E","3":"C6","4294967295":"wake"}

    with open(report_path) as f:
        for line in f:
            m = re.search(r'\[(\d+)\]\s+([\d.]+):\s+cpu_idle:\s+state=(\d+)\s+cpu_id=(\d+)', line)
            if not m:
                continue
            ts    = float(m.group(2))
            state = m.group(3)
            cpu_id = int(m.group(4))

            if state == "4294967295":
                if cpu_id in enter_times:
                    enter_ts, enter_state = enter_times.pop(cpu_id)
                    dur = (ts - enter_ts) * 1e6
                    sname = state_map.get(enter_state, f"state{enter_state}")
                    rows.append({
                        "timestamp_s": round(ts, 6),
                        "cpu": cpu_id,
                        "event": "idle_complete",
                        "requested_state": int(enter_state),
                        "duration_us": round(dur, 3),
                        "state_name": sname
                    })
            else:
                enter_times[cpu_id] = (ts, state)

    with open(csv_path, "w", newline="") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=["timestamp_s","cpu","event","requested_state","duration_us","state_name"])
            w.writeheader()
            w.writerows(rows)
        else:
            f.write("timestamp_s,cpu,event,requested_state,duration_us,state_name\n")
    print(f"[ftrace_sampler] Parsed {len(rows)} idle events -> {csv_path}", flush=True)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output-dir", required=True)
    p.add_argument("--duration", type=int, default=180)
    args = p.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    dat_path    = os.path.join(args.output_dir, "ftrace_trace.dat")
    report_path = os.path.join(args.output_dir, "ftrace_report.txt")
    csv_path    = os.path.join(args.output_dir, "idle_events.csv")

    print(f"[ftrace_sampler] Recording {args.duration}s ...", flush=True)
    ret = subprocess.run(
        ["trace-cmd", "record", "-e", "power:cpu_idle",
         "-b", "40000", "-o", dat_path, "sleep", str(args.duration)],
        capture_output=True
    )

    print("[ftrace_sampler] Generating report ...", flush=True)
    with open(report_path, "w") as rf:
        subprocess.run(["trace-cmd", "report", "-i", dat_path], stdout=rf, stderr=subprocess.DEVNULL)

    parse_ftrace_report(report_path, csv_path)

    for cleanup in [dat_path, report_path]:
        try:
            os.remove(cleanup)
        except Exception:
            pass

if __name__ == "__main__":
    main()
