"""
plot_all_workloads.py
=====================
Generates GPU, CPU power (RAPL), and CPU frequency plots for
GAN, GNN, and vLLM workloads, comparing C6-off vs C6-on (R00 vs R01).

Usage:
    python plot_all_workloads.py --results_dir <path_to_3workloads_dir>

Output per workload (gan / gnn / vllm):
    plots/<workload>/gpu_metrics_c6off_vs_c6on.png
    plots/<workload>/cpu_power_c6off_vs_c6on.png
    plots/<workload>/cpu_freq_c6off_vs_c6on.png
    plots/<workload>/cpu_freq_heatmap_c6off_vs_c6on.png
"""

import argparse
import collections
import json
import os
import statistics

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

NUM_CPUS = 32
WORKLOADS = ['GAN', 'GNN', 'VLLM']
CSTATES   = ['c6off', 'c6on']
COLORS    = {'c6off': '#1565C0', 'c6on': '#C62828'}
LABELS    = {'c6off': 'C6 Off (R00)', 'c6on': 'C6 On (R01)'}


# ──────────────────────────────────────────────────────────────────────────────
# Parsers
# ──────────────────────────────────────────────────────────────────────────────

def parse_rapl(path):
    """Returns dict: socket -> (times_sec, powers_w)"""
    by_sock = collections.defaultdict(list)
    with open(path) as f:
        for line in f:
            p = line.strip().split()
            if len(p) != 3:
                continue
            ts, sock, ej = int(p[0]), p[1], int(p[2])
            by_sock[sock].append((ts, ej))

    result = {}
    for sock, readings in by_sock.items():
        readings.sort()
        t0 = readings[0][0]
        times, powers = [], []
        for i in range(1, len(readings)):
            dt = readings[i][0] - readings[i-1][0]
            de = readings[i][1] - readings[i-1][1]
            if dt <= 0 or de < 0:
                continue
            w = de / 1e6 / (dt / 1000.0)
            if 0 < w < 500:
                times.append((readings[i][0] - t0) / 1000.0)
                powers.append(w)
        result[sock] = (times, powers)
    return result


def parse_cpu_freq(path):
    """Returns: (times_sec, freq_per_cpu_ghz[cpu_idx])"""
    rows = []
    with open(path) as f:
        for line in f:
            p = line.strip().split()
            if len(p) != NUM_CPUS + 1:
                continue
            rows.append((int(p[0]), [int(x) for x in p[1:]]))
    if not rows:
        return [], []
    t0 = rows[0][0]
    times = [(r[0] - t0) / 1000.0 for r in rows]
    freq_per_cpu = [[r[1][c] / 1e6 for r in rows] for c in range(NUM_CPUS)]
    return times, freq_per_cpu


def parse_gpu_trace(path):
    """
    Returns dict with lists: times, util, power, sm_freq, mem
    nvidia-smi CSV columns: index, timestamp, util, power, clocks.sm, memory.used
    """
    out = collections.defaultdict(list)
    t0 = None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('index') or line.startswith('#'):
                continue
            parts = [x.strip() for x in line.split(',')]
            if len(parts) < 6:
                continue
            try:
                idx   = int(parts[0])
                ts    = parts[1]          # human-readable; we use row order for time
                util  = float(parts[2].replace(' %', ''))
                power = float(parts[3].replace(' W', ''))
                freq  = float(parts[4].replace(' MHz', ''))
                mem   = float(parts[5].replace(' MiB', ''))
            except (ValueError, IndexError):
                continue
            out['idx'].append(idx)
            out['util'].append(util)
            out['power'].append(power)
            out['freq'].append(freq)
            out['mem'].append(mem)
    return out


def aggregate_gpu(gpu_data, n_gpu=4, interval_s=0.25):
    """Average across GPUs at each timestep, return (times, mean_util, mean_power, mean_freq, mean_mem)."""
    if not gpu_data.get('util'):
        return [], [], [], [], []
    total = len(gpu_data['util'])
    n_steps = total // n_gpu
    times, utils, powers, freqs, mems = [], [], [], [], []
    for step in range(n_steps):
        start = step * n_gpu
        end = start + n_gpu
        times.append(step * interval_s)
        utils.append(statistics.mean(gpu_data['util'][start:end]))
        powers.append(sum(gpu_data['power'][start:end]))   # total across GPUs
        freqs.append(statistics.mean(gpu_data['freq'][start:end]))
        mems.append(sum(gpu_data['mem'][start:end]))
    return times, utils, powers, freqs, mems


def aggregate_cpu_freq(times, freq_per_cpu):
    s0 = list(range(0, 16))
    s1 = list(range(16, 32))
    mean_all, mean_s0, mean_s1 = [], [], []
    for ti in range(len(times)):
        mean_all.append(statistics.mean(freq_per_cpu[c][ti] for c in range(NUM_CPUS)))
        mean_s0.append(statistics.mean(freq_per_cpu[c][ti] for c in s0))
        mean_s1.append(statistics.mean(freq_per_cpu[c][ti] for c in s1))
    return mean_all, mean_s0, mean_s1


def total_rapl_power(rapl):
    if '0' not in rapl or '1' not in rapl:
        return [], []
    t0a, p0 = rapl['0']
    t1a, p1 = rapl['1']
    times, total = [], []
    for i, t in enumerate(t0a):
        diffs = [abs(t - x) for x in t1a]
        j = diffs.index(min(diffs))
        if min(diffs) < 0.5:
            times.append(t)
            total.append(p0[i] + p1[j])
    return times, total


# ──────────────────────────────────────────────────────────────────────────────
# Load all trial data for one workload+cstate, average across trials
# ──────────────────────────────────────────────────────────────────────────────

def load_trial_dirs(results_base, workload, cstate):
    """Return sorted list of matching run directories."""
    prefix = f"{workload}_{cstate}_trial"
    return sorted([
        os.path.join(results_base, d)
        for d in os.listdir(results_base)
        if d.startswith(prefix) and os.path.isdir(os.path.join(results_base, d))
    ])


def smooth(arr, k=5):
    if len(arr) < k:
        return arr
    return list(np.convolve(arr, np.ones(k)/k, mode='same'))


# ──────────────────────────────────────────────────────────────────────────────
# Per-workload plots
# ──────────────────────────────────────────────────────────────────────────────

def plot_gpu(results_base, workload, out_dir):
    fig, axes = plt.subplots(3, 1, figsize=(13, 11), sharex=False)
    title_map = {'GAN': 'GAN (WGAN-GP, CIFAR-10)',
                 'GNN': 'GNN (GraphSAGE, ogbn-products)',
                 'VLLM': 'vLLM Inference (TinyLlama, rate=3 req/s)'}
    fig.suptitle(f"GPU Metrics — {title_map.get(workload, workload)}\n"
                 f"C6 Off vs C6 On  |  mean over 3 trials  |  4× Tesla V100",
                 fontsize=12, fontweight='bold', y=0.99)

    stats = {}
    for cstate in CSTATES:
        dirs = load_trial_dirs(results_base, workload, cstate)
        if not dirs:
            continue
        all_utils, all_powers, all_freqs = [], [], []
        for d in dirs:
            gp = os.path.join(d, 'gpu_trace.csv')
            if not os.path.exists(gp):
                continue
            gd = parse_gpu_trace(gp)
            t, u, pw, fr, mem = aggregate_gpu(gd)
            all_utils.append(u)
            all_powers.append(pw)
            all_freqs.append(fr)

        if not all_utils:
            continue

        # Trim to shortest
        min_len = min(len(x) for x in all_utils)
        times = [i * 0.25 for i in range(min_len)]
        mean_u  = [statistics.mean(all_utils[t][i]  for t in range(len(all_utils)))  for i in range(min_len)]
        mean_pw = [statistics.mean(all_powers[t][i] for t in range(len(all_powers))) for i in range(min_len)]
        mean_fr = [statistics.mean(all_freqs[t][i]  for t in range(len(all_freqs)))  for i in range(min_len)]

        c = COLORS[cstate]
        lbl = LABELS[cstate]
        axes[0].plot(times, smooth(mean_u),  color=c, lw=1.5, alpha=0.85, label=lbl)
        axes[1].plot(times, smooth(mean_pw), color=c, lw=1.5, alpha=0.85, label=lbl)
        axes[2].plot(times, smooth(mean_fr), color=c, lw=1.5, alpha=0.85, label=lbl)
        stats[cstate] = {
            'gpu_util_mean': statistics.mean(mean_u),
            'gpu_power_mean': statistics.mean(mean_pw),
            'gpu_freq_mean': statistics.mean(mean_fr),
        }

    axes[0].set_ylabel('GPU Utilization (%)', fontsize=10)
    axes[0].set_title('Mean GPU Utilization (avg across 4 GPUs)', fontsize=11)
    axes[0].legend(fontsize=9); axes[0].grid(True, alpha=0.3); axes[0].set_xlim(left=0)
    axes[0].set_xlabel('Time (s)', fontsize=10)

    axes[1].set_ylabel('Total GPU Power (W)', fontsize=10)
    axes[1].set_title('Total GPU Power Draw (sum across 4 GPUs)', fontsize=11)
    axes[1].legend(fontsize=9); axes[1].grid(True, alpha=0.3); axes[1].set_xlim(left=0)
    axes[1].set_xlabel('Time (s)', fontsize=10)

    axes[2].set_ylabel('SM Clock (MHz)', fontsize=10)
    axes[2].set_title('Mean GPU SM Clock Frequency', fontsize=11)
    axes[2].legend(fontsize=9); axes[2].grid(True, alpha=0.3); axes[2].set_xlim(left=0)
    axes[2].set_xlabel('Time (s)', fontsize=10)

    plt.tight_layout(rect=[0, 0, 1, 0.97])
    out = os.path.join(out_dir, f'gpu_metrics_c6off_vs_c6on.png')
    plt.savefig(out, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {out}")
    return stats


def plot_cpu_power(results_base, workload, out_dir):
    fig, axes = plt.subplots(3, 1, figsize=(13, 11))
    fig.suptitle(f"CPU Package Power (RAPL) — {workload}\n"
                 f"C6 Off vs C6 On  |  mean over 3 trials",
                 fontsize=12, fontweight='bold', y=0.99)

    stats = {}
    for cstate in CSTATES:
        dirs = load_trial_dirs(results_base, workload, cstate)
        if not dirs:
            continue

        all_total_times, all_total_pw = [], []
        all_s0_pw, all_s1_pw = [], []
        for d in dirs:
            rp = os.path.join(d, 'rapl_trace.txt')
            if not os.path.exists(rp):
                continue
            rapl = parse_rapl(rp)
            tt, tp = total_rapl_power(rapl)
            all_total_times.append(tt)
            all_total_pw.append(tp)
            if '0' in rapl: all_s0_pw.append(rapl['0'][1])
            if '1' in rapl: all_s1_pw.append(rapl['1'][1])

        if not all_total_pw:
            continue

        min_len = min(len(x) for x in all_total_pw)
        times = all_total_times[0][:min_len]
        mean_tp = [statistics.mean(all_total_pw[t][i] for t in range(len(all_total_pw))) for i in range(min_len)]

        c = COLORS[cstate]
        lbl = LABELS[cstate]
        axes[0].plot(times, smooth(mean_tp), color=c, lw=1.5, alpha=0.85, label=lbl)
        if all_s0_pw:
            min_s = min(len(x) for x in all_s0_pw)
            ms0 = [statistics.mean(all_s0_pw[t][i] for t in range(len(all_s0_pw))) for i in range(min_s)]
            rapl0 = parse_rapl(os.path.join(dirs[0], 'rapl_trace.txt'))
            t0 = rapl0.get('0', ([], []))[0][:min_s]
            axes[1].plot(t0, smooth(ms0), color=c, lw=1.5, alpha=0.85, label=lbl)
        if all_s1_pw:
            min_s = min(len(x) for x in all_s1_pw)
            ms1 = [statistics.mean(all_s1_pw[t][i] for t in range(len(all_s1_pw))) for i in range(min_s)]
            rapl1 = parse_rapl(os.path.join(dirs[0], 'rapl_trace.txt'))
            t1 = rapl1.get('1', ([], []))[0][:min_s]
            axes[2].plot(t1, smooth(ms1), color=c, lw=1.5, alpha=0.85, label=lbl)
        stats[cstate] = {
            'total_power_mean': statistics.mean(mean_tp) if mean_tp else 0,
            's0_power_mean': statistics.mean(statistics.mean(x) for x in all_s0_pw) if all_s0_pw else 0,
            's1_power_mean': statistics.mean(statistics.mean(x) for x in all_s1_pw) if all_s1_pw else 0,
        }

    for i, (ax, ttl, ylabel) in enumerate(zip(axes,
            ['Total CPU Power (Socket 0 + Socket 1)', 'Socket 0 Power', 'Socket 1 Power'],
            ['Total Power (W)', 'Power (W)', 'Power (W)'])):
        ax.set_title(ttl, fontsize=11)
        ax.set_ylabel(ylabel, fontsize=10)
        ax.set_xlabel('Time (s)', fontsize=10)
        ax.legend(fontsize=9); ax.grid(True, alpha=0.3); ax.set_xlim(left=0)

    plt.tight_layout(rect=[0, 0, 1, 0.97])
    out = os.path.join(out_dir, 'cpu_power_c6off_vs_c6on.png')
    plt.savefig(out, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {out}")
    return stats


def plot_cpu_freq(results_base, workload, out_dir):
    fig, axes = plt.subplots(3, 1, figsize=(13, 11))
    fig.suptitle(f"CPU Frequency — {workload}\nC6 Off vs C6 On  |  mean over 3 trials",
                 fontsize=12, fontweight='bold', y=0.99)

    fig2, axes2 = plt.subplots(1, 2, figsize=(16, 8))
    fig2.suptitle(f"Per-CPU Frequency Heatmap — {workload}\nLeft: C6 Off | Right: C6 On",
                  fontsize=12, fontweight='bold')

    for cs_idx, cstate in enumerate(CSTATES):
        dirs = load_trial_dirs(results_base, workload, cstate)
        if not dirs:
            continue

        first_times, first_freqs = None, None
        all_mean_all, all_s0, all_s1 = [], [], []
        for d in dirs:
            fp = os.path.join(d, 'cpu_freq_trace.txt')
            if not os.path.exists(fp):
                continue
            times, freq_per_cpu = parse_cpu_freq(fp)
            if not times:
                continue
            if first_times is None:
                first_times, first_freqs = times, freq_per_cpu
            ma, ms0, ms1 = aggregate_cpu_freq(times, freq_per_cpu)
            all_mean_all.append(ma)
            all_s0.append(ms0)
            all_s1.append(ms1)

        if not all_mean_all:
            continue

        min_len = min(len(x) for x in all_mean_all)
        times_tr = first_times[:min_len]
        mean_all = [statistics.mean(all_mean_all[t][i] for t in range(len(all_mean_all))) for i in range(min_len)]
        mean_s0  = [statistics.mean(all_s0[t][i]      for t in range(len(all_s0)))       for i in range(min_len)]
        mean_s1  = [statistics.mean(all_s1[t][i]      for t in range(len(all_s1)))       for i in range(min_len)]

        c = COLORS[cstate]; lbl = LABELS[cstate]
        axes[0].plot(times_tr, smooth(mean_all), color=c, lw=1.5, alpha=0.85, label=lbl)
        axes[1].plot(times_tr, smooth(mean_s0),  color=c, lw=1.5, alpha=0.85, label=lbl)
        axes[2].plot(times_tr, smooth(mean_s1),  color=c, lw=1.5, alpha=0.85, label=lbl)

        # Heatmap for first trial
        if first_times and first_freqs:
            ax2 = axes2[cs_idx]
            matrix = np.array([[first_freqs[c][t] for t in range(len(first_times))]
                               for c in range(NUM_CPUS)])
            im = ax2.imshow(matrix, aspect='auto', origin='lower',
                            cmap='RdYlGn', vmin=1.2, vmax=3.6,
                            extent=[first_times[0], first_times[-1], 0, NUM_CPUS])
            ax2.set_xlabel('Time (s)', fontsize=10)
            ax2.set_ylabel('Logical CPU Index', fontsize=10)
            ax2.set_title(f'{workload} — {LABELS[cstate]}', fontsize=11, fontweight='bold')
            ax2.axhline(16, color='white', lw=1.5, ls='--', alpha=0.7)
            ax2.text(2, 3, 'Socket 0', color='white', fontsize=9, fontweight='bold')
            ax2.text(2, 19, 'Socket 1', color='white', fontsize=9, fontweight='bold')
            plt.colorbar(im, ax=ax2, label='Frequency (GHz)')

    for ax, ttl, ylabel in zip(axes,
            ['Mean Frequency (all 32 CPUs)', 'Socket 0 Freq (CPUs 0–15)', 'Socket 1 Freq (CPUs 16–31)'],
            ['GHz', 'GHz', 'GHz']):
        ax.set_title(ttl, fontsize=11)
        ax.set_ylabel(ylabel, fontsize=10)
        ax.set_xlabel('Time (s)', fontsize=10)
        ax.axhline(3.2, color='gray', ls=':', lw=0.8, alpha=0.6, label='Base 3.2 GHz')
        ax.axhline(3.6, color='purple', ls=':', lw=0.8, alpha=0.6, label='Turbo 3.6 GHz')
        ax.legend(fontsize=9); ax.grid(True, alpha=0.3); ax.set_ylim(0, 4.0); ax.set_xlim(left=0)

    fig.tight_layout(rect=[0, 0, 1, 0.97])
    out1 = os.path.join(out_dir, 'cpu_freq_c6off_vs_c6on.png')
    fig.savefig(out1, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"  Saved: {out1}")

    fig2.tight_layout()
    out2 = os.path.join(out_dir, 'cpu_freq_heatmap_c6off_vs_c6on.png')
    fig2.savefig(out2, dpi=150, bbox_inches='tight')
    plt.close(fig2)
    print(f"  Saved: {out2}")


# ──────────────────────────────────────────────────────────────────────────────
# C-State residency + perf summary
# ──────────────────────────────────────────────────────────────────────────────

def compute_cstate_residency(pre_json, post_json):
    """Returns dict: state_name -> residency_fraction (time in state / total time)"""
    try:
        pre  = json.load(open(pre_json))
        post = json.load(open(post_json))
    except Exception:
        return {}

    delta_time = {}
    delta_total = 0
    cpus = list(pre['cpus'].keys())
    for cpu in cpus:
        for state, pv in pre['cpus'][cpu].items():
            pv2 = post['cpus'].get(cpu, {}).get(state, {})
            dt = pv2.get('time_us', 0) - pv.get('time_us', 0)
            if dt > 0:
                delta_time[state] = delta_time.get(state, 0) + dt
                delta_total += dt

    if delta_total == 0:
        return {}
    return {k: v / delta_total for k, v in delta_time.items()}


def perf_summary(results_base, out_dir):
    report = {}
    for workload in WORKLOADS:
        report[workload] = {}
        for cstate in CSTATES:
            dirs = load_trial_dirs(results_base, workload, cstate)
            if not dirs:
                continue
            elapsed_vals, c6_res, c0_res = [], [], []
            for d in dirs:
                # elapsed
                summary_path = os.path.join(d, 'run_summary.json')
                if os.path.exists(summary_path):
                    try:
                        s = json.load(open(summary_path))
                        elapsed_vals.append(s.get('elapsed_s', 0))
                    except Exception:
                        pass
                # C-state residency
                pre  = os.path.join(d, 'cstate_pre.json')
                post = os.path.join(d, 'cstate_post.json')
                if os.path.exists(pre) and os.path.exists(post):
                    res = compute_cstate_residency(pre, post)
                    total_c6 = sum(v for k, v in res.items() if 'C6' in k.upper() or 'C3' in k.upper())
                    total_c0 = sum(v for k, v in res.items() if k.upper().startswith('C0'))
                    c6_res.append(total_c6)
                    c0_res.append(total_c0)

            report[workload][cstate] = {
                'elapsed_mean_s': statistics.mean(elapsed_vals) if elapsed_vals else 0,
                'elapsed_std_s':  statistics.stdev(elapsed_vals) if len(elapsed_vals) > 1 else 0,
                'c6_residency_mean': statistics.mean(c6_res) if c6_res else 0,
                'c0_residency_mean': statistics.mean(c0_res) if c0_res else 0,
                'n_trials': len(elapsed_vals),
            }

    # Print table
    print("\n" + "="*70)
    print("  PERFORMANCE & C-STATE RESIDENCY SUMMARY")
    print("="*70)
    for workload in WORKLOADS:
        if workload not in report:
            continue
        d_off = report[workload].get('c6off', {})
        d_on  = report[workload].get('c6on',  {})
        t_off = d_off.get('elapsed_mean_s', 0)
        t_on  = d_on.get('elapsed_mean_s',  0)
        if t_off > 0 and t_on > 0:
            delta_pct = (t_off - t_on) / t_off * 100
        else:
            delta_pct = 0.0

        print(f"\n  {workload}")
        print(f"    Runtime:  C6-off={t_off:.1f}s+/-{d_off.get('elapsed_std_s',0):.1f}  "
              f"C6-on={t_on:.1f}s+/-{d_on.get('elapsed_std_s',0):.1f}  "
              f"Delta={delta_pct:+.1f}% ({'faster' if delta_pct>0 else 'slower'} with C6)")
        print(f"    C6 residency: C6-off={d_off.get('c6_residency_mean',0)*100:.1f}%  "
              f"C6-on={d_on.get('c6_residency_mean',0)*100:.1f}%")
        print(f"    C0 residency: C6-off={d_off.get('c0_residency_mean',0)*100:.1f}%  "
              f"C6-on={d_on.get('c0_residency_mean',0)*100:.1f}%")

    # Write JSON
    out_json = os.path.join(out_dir, 'perf_cstate_summary.json')
    with open(out_json, 'w') as f:
        json.dump(report, f, indent=2)
    print(f"\n  Written: {out_json}")
    print("="*70)
    return report


# ──────────────────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--results_dir', required=True,
                        help='Path to the 3workloads_* directory on local machine')
    parser.add_argument('--plots_base', default=None,
                        help='Base directory for plots (default: <results_dir>/../../../plots)')
    args = parser.parse_args()

    results_dir = args.results_dir
    if args.plots_base:
        plots_base = args.plots_base
    else:
        plots_base = os.path.join(os.path.dirname(results_dir), '..', '..', 'plots')
        plots_base = os.path.normpath(plots_base)

    print(f"Results dir : {results_dir}")
    print(f"Plots base  : {plots_base}")

    for workload in WORKLOADS:
        wl_lower = workload.lower()
        out_dir = os.path.join(plots_base, wl_lower)
        os.makedirs(out_dir, exist_ok=True)

        dirs_any = load_trial_dirs(results_dir, workload, 'c6off') + \
                   load_trial_dirs(results_dir, workload, 'c6on')
        if not dirs_any:
            print(f"\n[{workload}] No data found — skipping")
            continue

        print(f"\n[{workload}]")
        print("  Plotting GPU metrics...")
        gpu_stats = plot_gpu(results_dir, workload, out_dir)
        print("  Plotting CPU power...")
        cpu_stats = plot_cpu_power(results_dir, workload, out_dir)
        print("  Plotting CPU frequency...")
        plot_cpu_freq(results_dir, workload, out_dir)

    # Summary table
    print("\nGenerating perf + C-state residency summary...")
    summary_out_dir = os.path.join(plots_base)
    os.makedirs(summary_out_dir, exist_ok=True)
    perf_summary(results_dir, summary_out_dir)


if __name__ == '__main__':
    main()
