#!/usr/bin/env python3
"""
Lightweight profiling orchestrator.
Launches RAPL, GPU, cstate samplers + ftrace in parallel with the workload.
"""
import subprocess, os, sys, time, json, signal, argparse, threading

TOOLKIT = os.path.dirname(os.path.abspath(__file__))

def run_sampler(cmd, log_path):
    with open(log_path, "w") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=lf)
    return proc

def snapshot_cpuidle(path):
    """Dump cpuidle sysfs before/after."""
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

def snapshot_msr(path):
    for rdmsr_bin in ["/usr/sbin/rdmsr", "/usr/bin/rdmsr", "rdmsr"]:
        try:
            val = subprocess.check_output([rdmsr_bin,"-p","0","0xE2"],
                                          stderr=subprocess.DEVNULL).decode().strip()
            with open(path,"w") as f:
                json.dump({"MSR_PKG_CST_CONFIG_CONTROL": val, "rdmsr_path": rdmsr_bin}, f, indent=2)
            return
        except Exception:
            pass
    with open(path,"w") as f:
        json.dump({"MSR_PKG_CST_CONFIG_CONTROL": "unavailable"}, f, indent=2)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cmd", required=True, help="Workload command to run")
    p.add_argument("--output", required=True, help="Output directory")
    p.add_argument("--rapl_interval_ms", type=float, default=500)
    p.add_argument("--gpu_interval_ms",  type=float, default=500)
    p.add_argument("--cstate_interval_ms", type=float, default=500)
    p.add_argument("--cpuidle_snapshot", action="store_true", default=True)
    p.add_argument("--msr_snapshot",     action="store_true", default=True)
    p.add_argument("--trace_idle",       action="store_true", default=True)
    args = p.parse_args()

    os.makedirs(args.output, exist_ok=True)

    # Write config
    with open(os.path.join(args.output, "config.json"), "w") as f:
        json.dump(vars(args), f, indent=2)

    # Snapshots before
    if args.cpuidle_snapshot:
        snapshot_cpuidle(os.path.join(args.output, "cpuidle_before.json"))
    if args.msr_snapshot:
        snapshot_msr(os.path.join(args.output, "msr_state.json"))

    py = sys.executable
    procs = []

    # Start samplers
    rapl_out = os.path.join(args.output, "rapl_trace.csv")
    rapl_p = subprocess.Popen(
        [py, os.path.join(TOOLKIT, "rapl_sampler.py"),
         "--output", rapl_out, "--interval_ms", str(args.rapl_interval_ms)],
        stdout=open(os.path.join(args.output,"rapl_sampler.log"),"w"),
        stderr=subprocess.STDOUT
    )
    procs.append(rapl_p)

    gpu_out = os.path.join(args.output, "gpu_trace.csv")
    gpu_p = subprocess.Popen(
        [py, os.path.join(TOOLKIT, "gpu_sampler.py"),
         "--output", gpu_out, "--interval_ms", str(args.gpu_interval_ms)],
        stdout=open(os.path.join(args.output,"gpu_sampler.log"),"w"),
        stderr=subprocess.STDOUT
    )
    procs.append(gpu_p)

    cstate_out = os.path.join(args.output, "cstate_trace.csv")
    cstate_p = subprocess.Popen(
        [py, os.path.join(TOOLKIT, "cstate_monitor.py"),
         "--output", cstate_out, "--interval_ms", str(args.cstate_interval_ms)],
        stdout=open(os.path.join(args.output,"cstate_monitor.log"),"w"),
        stderr=subprocess.STDOUT
    )
    procs.append(cstate_p)

    # Start ftrace in background (trace-cmd record runs for workload duration + buffer)
    idle_csv = os.path.join(args.output, "idle_events.csv")
    ftrace_log = os.path.join(args.output, "ftrace_sampler.log")
    dat_path   = os.path.join(args.output, "ftrace_trace.dat")
    trace_cmd_bin = "/usr/bin/trace-cmd"
    for _tc in ["/usr/bin/trace-cmd", "/usr/local/bin/trace-cmd", "trace-cmd"]:
        if os.path.exists(_tc) or _tc == "trace-cmd":
            trace_cmd_bin = _tc
            break
    ftrace_p = subprocess.Popen(
        [trace_cmd_bin, "record", "-e", "power:cpu_idle",
         "-b", "40000", "-o", dat_path],
        stdout=open(ftrace_log,"w"), stderr=subprocess.STDOUT
    )

    # Run workload
    t_start = time.time()
    with open(os.path.join(args.output,"training_output.log"),"w") as wlog:
        wret = subprocess.run(args.cmd, shell=True, stdout=wlog, stderr=wlog)
    t_end = time.time()
    duration = t_end - t_start

    # Stop ftrace — trace-cmd can take minutes to flush large per-CPU buffers after SIGINT.
    ftrace_error = None
    try:
        try:
            ftrace_p.send_signal(signal.SIGINT)
        except (ProcessLookupError, OSError):
            pass
        time.sleep(2)
        deadline = time.time() + 300
        while time.time() < deadline:
            if ftrace_p.poll() is not None:
                break
            try:
                ftrace_p.wait(timeout=5)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            if ftrace_p.poll() is None:
                try:
                    ftrace_p.terminate()
                    ftrace_p.wait(timeout=60)
                except Exception:
                    try:
                        ftrace_p.kill()
                    except Exception:
                        pass
                    try:
                        ftrace_p.wait(timeout=15)
                    except Exception:
                        pass
    except Exception as e:
        ftrace_error = str(e)

    # Parse ftrace
    report_path = os.path.join(args.output, "ftrace_report.txt")
    try:
        if not os.path.exists(dat_path) or os.path.getsize(dat_path) == 0:
            raise RuntimeError("missing or empty ftrace_trace.dat after stop")
        with open(report_path,"w") as rf:
            subprocess.run([trace_cmd_bin,"report","-i",dat_path], stdout=rf, stderr=subprocess.DEVNULL)
        # Parse to CSV
        sys.path.insert(0, TOOLKIT)
        from ftrace_sampler import parse_ftrace_report
        parse_ftrace_report(report_path, idle_csv)
        try:
            os.remove(dat_path)
        except OSError:
            pass
        try:
            os.remove(report_path)
        except OSError:
            pass
    except Exception as e:
        print(f"[orchestrator] ftrace parse error: {e}", flush=True)
        if ftrace_error:
            print(f"[orchestrator] ftrace stop note: {ftrace_error}", flush=True)
        with open(idle_csv,"w") as f:
            f.write("timestamp_s,cpu,event,requested_state,duration_us,state_name\n")

    # Stop samplers
    for proc in procs:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass

    # Snapshot after
    if args.cpuidle_snapshot:
        snapshot_cpuidle(os.path.join(args.output, "cpuidle_after.json"))

    # Write run metadata
    meta = {
        "train_duration_s": round(duration, 3),
        "train_returncode": wret.returncode,
        "end_time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if ftrace_error:
        meta["ftrace_stop_warning"] = ftrace_error
    with open(os.path.join(args.output,"run_metadata.json"),"w") as f:
        json.dump(meta, f, indent=2)

    print(f"[orchestrator] Done. Duration={duration:.1f}s  returncode={wret.returncode}", flush=True)

if __name__ == "__main__":
    main()
