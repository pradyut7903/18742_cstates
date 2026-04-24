#!/usr/bin/env python3
"""
Agentic Workload Profiling Orchestrator.

Launches all samplers (RAPL, GPU, C-state, CPU freq, memory) in parallel
with the workload process, then cleans up and writes metadata.

Usage:
  sudo python3 profiling_orchestrator.py \
      --cmd "python3 workloads/react_hotpotqa.py --output traces/run1 --num_tasks 20" \
      --output traces/REACT_c6off_trial1 \
      --workload_tag REACT \
      --cstate_config c6off
"""
import subprocess, os, sys, time, json, signal, argparse, shutil

PROFILING_DIR = os.path.dirname(os.path.abspath(__file__))

def snapshot_cpuidle(path):
    import json as _json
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
        _json.dump(snap, f, indent=2)
    print(f"[orchestrator] C-state snapshot -> {path}", flush=True)

def start_sampler(py, script, extra_args, log_path):
    cmd = [py, script] + extra_args
    with open(log_path, "w") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT)
    return proc

def run_perf_stat(cmd_str, output_path, duration_s=None):
    """Run perf stat alongside the workload. Returns Popen."""
    perf_args = [
        "perf", "stat",
        "-e", "instructions,cycles,cache-misses,cache-references,"
              "LLC-loads,LLC-load-misses,LLC-stores,"
              "branch-misses,branches,"
              "context-switches,cpu-migrations,"
              "page-faults,minor-faults,major-faults",
        "-I", "1000",   # 1s intervals
        "-o", output_path,
        "--", "bash", "-c", cmd_str
    ]
    return subprocess.Popen(perf_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cmd", required=True, help="Workload command to run (quoted string)")
    p.add_argument("--output", required=True, help="Output directory for this run")
    p.add_argument("--workload_tag", default="AGENT", help="e.g. REACT, RAG, LANGCHAIN, SWEA, REFLEX")
    p.add_argument("--cstate_config", default="c6on", help="c6on or c6off")
    p.add_argument("--interval_ms", type=float, default=250)
    p.add_argument("--skip_ftrace", action="store_true", help="Skip ftrace (no trace-cmd available)")
    p.add_argument("--skip_perf",   action="store_true", help="Skip perf stat")
    p.add_argument(
        "--ftrace_events",
        default="power:cpu_idle,power:power_domain_target",
        help="Comma-separated trace-cmd events",
    )
    args = p.parse_args()

    os.makedirs(args.output, exist_ok=True)
    py = sys.executable

    # ---- Write run config ----
    with open(os.path.join(args.output, "config.json"), "w") as f:
        json.dump(vars(args), f, indent=2)

    # ---- C-state snapshot before ----
    snapshot_cpuidle(os.path.join(args.output, "cpuidle_before.json"))

    # ---- Start samplers ----
    samplers = []

    rapl_p = start_sampler(
        py,
        os.path.join(PROFILING_DIR, "rapl_sampler.py"),
        ["--output", os.path.join(args.output, "rapl_trace.csv"),
         "--interval_ms", str(args.interval_ms)],
        os.path.join(args.output, "rapl_sampler.log")
    )
    samplers.append(rapl_p)

    gpu_p = start_sampler(
        py,
        os.path.join(PROFILING_DIR, "gpu_sampler.py"),
        ["--output", os.path.join(args.output, "gpu_trace.csv"),
         "--interval_ms", str(args.interval_ms)],
        os.path.join(args.output, "gpu_sampler.log")
    )
    samplers.append(gpu_p)

    cstate_p = start_sampler(
        py,
        os.path.join(PROFILING_DIR, "cstate_monitor.py"),
        ["--output", os.path.join(args.output, "cstate_trace.csv"),
         "--interval_ms", str(args.interval_ms)],
        os.path.join(args.output, "cstate_monitor.log")
    )
    samplers.append(cstate_p)

    cpu_p = start_sampler(
        py,
        os.path.join(PROFILING_DIR, "cpu_sampler.py"),
        ["--output", os.path.join(args.output, "cpu_trace.csv"),
         "--interval_ms", str(args.interval_ms)],
        os.path.join(args.output, "cpu_sampler.log")
    )
    samplers.append(cpu_p)

    mem_p = start_sampler(
        py,
        os.path.join(PROFILING_DIR, "memory_sampler.py"),
        ["--output", os.path.join(args.output, "memory_trace.csv"),
         "--interval_ms", "1000"],
        os.path.join(args.output, "memory_sampler.log")
    )
    samplers.append(mem_p)

    # ---- Start ftrace ----
    ftrace_p = None
    dat_path = os.path.join(args.output, "ftrace_trace.dat")
    if not args.skip_ftrace:
        trace_cmd_bin = shutil.which("trace-cmd") or "trace-cmd"
        try:
            events = [e.strip() for e in args.ftrace_events.split(",") if e.strip()]
            trace_cmd = [trace_cmd_bin, "record"]
            for ev in events:
                trace_cmd.extend(["-e", ev])
            trace_cmd.extend(["-b", "40000", "-o", dat_path])
            ftrace_p = subprocess.Popen(
                trace_cmd,
                stdout=open(os.path.join(args.output, "ftrace.log"), "w"),
                stderr=subprocess.STDOUT
            )
            print("[orchestrator] ftrace started", flush=True)
        except Exception as e:
            print(f"[orchestrator] ftrace start failed: {e}", flush=True)
            ftrace_p = None

    # ---- Run workload ----
    print(f"[orchestrator] Starting workload: {args.cmd}", flush=True)
    t_start = time.time()
    with open(os.path.join(args.output, "workload_output.log"), "w") as wlog:
        wret = subprocess.run(args.cmd, shell=True, stdout=wlog, stderr=wlog)
    t_end = time.time()
    duration = t_end - t_start
    print(f"[orchestrator] Workload done. Duration={duration:.1f}s rc={wret.returncode}", flush=True)

    # ---- Stop ftrace ----
    if ftrace_p is not None:
        try:
            ftrace_p.send_signal(signal.SIGINT)
            ftrace_p.wait(timeout=300)
        except Exception as e:
            print(f"[orchestrator] ftrace stop: {e}", flush=True)
            try:
                ftrace_p.kill()
                ftrace_p.wait(timeout=15)
            except Exception:
                pass

        # Parse ftrace
        trace_cmd_bin = shutil.which("trace-cmd") or "trace-cmd"
        report_path = os.path.join(args.output, "ftrace_report.txt")
        idle_csv    = os.path.join(args.output, "idle_events.csv")
        try:
            if os.path.exists(dat_path) and os.path.getsize(dat_path) > 0:
                with open(report_path, "w") as rf:
                    subprocess.run([trace_cmd_bin, "report", "-i", dat_path],
                                   stdout=rf, stderr=subprocess.DEVNULL)
                sys.path.insert(0, PROFILING_DIR)
                from ftrace_sampler import parse_ftrace_report
                parse_ftrace_report(report_path, idle_csv)
                for f in [dat_path, report_path]:
                    try:
                        os.remove(f)
                    except OSError:
                        pass
            else:
                open(idle_csv, "w").write("timestamp_s,cpu,event,requested_state,duration_us,state_name\n")
        except Exception as e:
            print(f"[orchestrator] ftrace parse error: {e}", flush=True)
            open(idle_csv, "w").write("timestamp_s,cpu,event,requested_state,duration_us,state_name\n")

    # ---- Stop all samplers ----
    for proc in samplers:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass

    # ---- C-state snapshot after ----
    snapshot_cpuidle(os.path.join(args.output, "cpuidle_after.json"))

    # ---- Write metadata ----
    meta = {
        "workload_tag": args.workload_tag,
        "cstate_config": args.cstate_config,
        "command": args.cmd,
        "duration_s": round(duration, 3),
        "returncode": wret.returncode,
        "end_time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "traces": {
            "gpu": "gpu_trace.csv",
            "rapl": "rapl_trace.csv",
            "cstate": "cstate_trace.csv",
            "cpu": "cpu_trace.csv",
            "memory": "memory_trace.csv",
            "idle_events": "idle_events.csv",
            "cpuidle_before": "cpuidle_before.json",
            "cpuidle_after": "cpuidle_after.json",
        }
    }
    with open(os.path.join(args.output, "run_metadata.json"), "w") as f:
        json.dump(meta, f, indent=2)

    print(f"[orchestrator] All traces written to: {args.output}", flush=True)

if __name__ == "__main__":
    main()
