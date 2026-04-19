"""
GPU frequency, utilization, power, and memory plot across time.
Generates plots for R00 (C6 off) and R01 (C6 on) for comparison.
"""
import csv
import datetime
import os
import collections
import statistics

BASE = r"c:\Users\Prodyut\Downloads\cstates_master"

def parse_gpu_trace(path):
    """Parse nvidia-smi CSV. Returns dict of gpu_id -> list of (t_sec, util, power, freq_mhz, mem_mib)."""
    gpus = collections.defaultdict(list)
    t0 = None
    with open(path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            row = {k.strip(): v.strip() for k, v in row.items()}
            try:
                gpu_id = int(row['index'])
                ts_str = row['timestamp']
                ts = datetime.datetime.strptime(ts_str, "%Y/%m/%d %H:%M:%S.%f")
                if t0 is None:
                    t0 = ts
                t_sec = (ts - t0).total_seconds()

                util = float(row.get('utilization.gpu [%]', '0').replace('%', '').strip())
                power = float(row.get('power.draw [W]', '0').replace('W', '').strip())
                freq = float(row.get('clocks.current.sm [MHz]', '0').replace('MHz', '').strip())
                mem = float(row.get('memory.used [MiB]', '0').replace('MiB', '').strip())

                gpus[gpu_id].append((t_sec, util, power, freq, mem))
            except Exception:
                continue
    return gpus


def plot_comparison(r00_path, r01_path, out_dir):
    """Plot GPU frequency, util, power, memory for R00 vs R01."""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import matplotlib.gridspec as gridspec
        import numpy as np
    except ImportError:
        print("matplotlib not available — install it with: pip install matplotlib")
        return

    r00 = parse_gpu_trace(r00_path)
    r01 = parse_gpu_trace(r01_path)

    # Aggregate across GPUs (average at each time step)
    def aggregate(gpus_dict):
        """Average across all GPUs at each timestamp (by nearest 0.5s bucket)."""
        all_data = []
        for gpu_id, readings in gpus_dict.items():
            all_data.extend(readings)
        # Sort by time
        all_data.sort(key=lambda x: x[0])
        # Bucket into 0.5s intervals
        buckets = collections.defaultdict(list)
        for (t, util, power, freq, mem) in all_data:
            bucket = round(t * 2) / 2  # round to nearest 0.5s
            buckets[bucket].append((util, power, freq, mem))
        times = sorted(buckets.keys())
        utils = [statistics.mean([x[0] for x in buckets[t]]) for t in times]
        powers = [statistics.mean([x[1] for x in buckets[t]]) for t in times]
        freqs = [statistics.mean([x[2] for x in buckets[t]]) for t in times]
        mems = [statistics.mean([x[3] for x in buckets[t]]) for t in times]
        return times, utils, powers, freqs, mems

    t00, u00, p00, f00, m00 = aggregate(r00)
    t01, u01, p01, f01, m01 = aggregate(r01)

    # --- Figure 1: GPU SM Frequency over time ---
    fig, axes = plt.subplots(4, 1, figsize=(14, 14), sharex=False)
    fig.suptitle("GPU Metrics: R00 (C6 Off) vs R01 (C6 On)\nRL Workload (GRPO/TinyLlama, 15 steps, batch=4)",
                 fontsize=13, fontweight='bold', y=0.98)

    colors = {'r00': '#2196F3', 'r01': '#F44336'}
    lw = 1.2

    # Panel 1: SM Frequency
    ax = axes[0]
    ax.plot(t00, f00, color=colors['r00'], lw=lw, label='R00: Default + C6 Off', alpha=0.85)
    ax.plot(t01, f01, color=colors['r01'], lw=lw, label='R01: Default + C6 On', alpha=0.85)
    ax.axhline(1312, color='gray', ls='--', lw=0.8, label='Max SM freq (1312 MHz)')
    ax.set_ylabel('SM Clock Frequency (MHz)', fontsize=10)
    ax.set_title('GPU SM Clock Frequency', fontsize=11)
    ax.legend(loc='upper right', fontsize=9)
    ax.set_ylim(0, 1450)
    ax.grid(True, alpha=0.3)
    # Annotate idle vs active
    ax.annotate('Model loading', xy=(2, 800), fontsize=8, color='gray',
                xytext=(5, 1100), arrowprops=dict(arrowstyle='->', color='gray', lw=0.8))
    ax.set_xlabel('Time (s)', fontsize=10)

    # Panel 2: GPU Utilization
    ax = axes[1]
    ax.plot(t00, u00, color=colors['r00'], lw=lw, label='R00: Default + C6 Off', alpha=0.85)
    ax.plot(t01, u01, color=colors['r01'], lw=lw, label='R01: Default + C6 On', alpha=0.85)
    ax.set_ylabel('GPU Utilization (%)', fontsize=10)
    ax.set_title('GPU Utilization (avg across 4 V100s)', fontsize=11)
    ax.legend(loc='upper right', fontsize=9)
    ax.set_ylim(0, 105)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel('Time (s)', fontsize=10)

    # Panel 3: GPU Power
    ax = axes[2]
    ax.plot(t00, p00, color=colors['r00'], lw=lw, label='R00: Default + C6 Off', alpha=0.85)
    ax.plot(t01, p01, color=colors['r01'], lw=lw, label='R01: Default + C6 On', alpha=0.85)
    ax.set_ylabel('GPU Power Draw (W)', fontsize=10)
    ax.set_title('GPU Power Draw (avg across 4 V100s)', fontsize=11)
    ax.legend(loc='upper right', fontsize=9)
    ax.set_ylim(0, 350)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel('Time (s)', fontsize=10)

    # Panel 4: GPU Memory
    ax = axes[3]
    ax.plot(t00, m00, color=colors['r00'], lw=lw, label='R00: Default + C6 Off', alpha=0.85)
    ax.plot(t01, m01, color=colors['r01'], lw=lw, label='R01: Default + C6 On', alpha=0.85)
    ax.axhline(16384, color='gray', ls='--', lw=0.8, alpha=0.5, label='Max memory (16 GB)')
    ax.set_ylabel('GPU Memory Used (MiB)', fontsize=10)
    ax.set_title('GPU Memory Usage (avg across 4 V100s)', fontsize=11)
    ax.legend(loc='upper right', fontsize=9)
    ax.set_ylim(0, 18000)
    ax.grid(True, alpha=0.3)
    ax.set_xlabel('Time (s)', fontsize=10)

    plt.tight_layout(rect=[0, 0, 1, 0.97])
    out_path = os.path.join(out_dir, 'gpu_metrics_r00_vs_r01.png')
    plt.savefig(out_path, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"Saved: {out_path}")

    # --- Figure 2: GPU frequency for each GPU separately (R00 only) ---
    fig2, axes2 = plt.subplots(4, 1, figsize=(14, 12), sharex=True)
    fig2.suptitle("Per-GPU SM Clock Frequency — R00 (Default + C6 Off)\nShowing bursty kernel launch pattern",
                  fontsize=12, fontweight='bold')

    gpu_colors = ['#1565C0', '#AD1457', '#2E7D32', '#E65100']
    for i, (gpu_id, readings) in enumerate(sorted(r00.items())):
        times_g = [r[0] for r in readings]
        freqs_g = [r[3] for r in readings]
        ax2 = axes2[i]
        ax2.plot(times_g, freqs_g, color=gpu_colors[i], lw=1.0, label=f'GPU {gpu_id}')
        ax2.fill_between(times_g, freqs_g, alpha=0.15, color=gpu_colors[i])
        ax2.set_ylabel('SM Freq (MHz)', fontsize=9)
        ax2.set_title(f'GPU {gpu_id} — Tesla V100-SXM2-16GB', fontsize=10)
        ax2.set_ylim(0, 1450)
        ax2.legend(loc='upper right', fontsize=9)
        ax2.grid(True, alpha=0.3)

    axes2[-1].set_xlabel('Time since start (s)', fontsize=10)
    plt.tight_layout()
    out_path2 = os.path.join(out_dir, 'gpu_freq_per_gpu_r00.png')
    plt.savefig(out_path2, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"Saved: {out_path2}")

    # --- Figure 3: Zoomed SM Frequency (R00 only, first 30s to show structure) ---
    fig3, ax3 = plt.subplots(figsize=(14, 5))
    # Take GPU 0 from R00
    readings_g0 = r00[0]
    times_zoom = [r[0] for r in readings_g0]
    freqs_zoom = [r[3] for r in readings_g0]
    utils_zoom = [r[1] for r in readings_g0]

    ax3_twin = ax3.twinx()
    line1, = ax3.plot(times_zoom, freqs_zoom, color='#1565C0', lw=1.5,
                      label='SM Freq (MHz)', zorder=3)
    line2, = ax3_twin.plot(times_zoom, utils_zoom, color='#FF6F00', lw=1.5,
                           alpha=0.7, label='GPU Util (%)', zorder=2)
    ax3.fill_between(times_zoom, freqs_zoom, alpha=0.1, color='#1565C0')

    ax3.set_xlabel('Time since start (s)', fontsize=11)
    ax3.set_ylabel('SM Clock Frequency (MHz)', fontsize=11, color='#1565C0')
    ax3_twin.set_ylabel('GPU Utilization (%)', fontsize=11, color='#FF6F00')
    ax3.set_ylim(0, 1500)
    ax3_twin.set_ylim(0, 100)
    ax3.tick_params(axis='y', colors='#1565C0')
    ax3_twin.tick_params(axis='y', colors='#FF6F00')

    ax3.set_title('GPU 0 — SM Frequency & Utilization over Time\nR00 (Default + C6 Off) — Full Run\nEach "burst" = one GRPO step (generate→reward→update)',
                  fontsize=11, fontweight='bold')
    ax3.grid(True, alpha=0.3)
    ax3.legend(handles=[line1, line2], loc='upper left', fontsize=9)

    plt.tight_layout()
    out_path3 = os.path.join(out_dir, 'gpu_freq_util_r00_gpu0.png')
    plt.savefig(out_path3, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"Saved: {out_path3}")

    # --- Print stats ---
    print("\n=== GPU Memory Usage Statistics ===")
    for gpu_id, readings in sorted(r00.items()):
        mems = [r[4] for r in readings if r[4] > 0]
        if mems:
            print(f"  GPU {gpu_id}: peak={max(mems):.0f} MiB ({max(mems)/16384*100:.1f}% of 16 GB)")

    print("\n=== GPU Frequency Statistics ===")
    for gpu_id, readings in sorted(r00.items()):
        freqs = [r[3] for r in readings]
        active = [f for f in freqs if f > 200]
        print(f"  GPU {gpu_id}: idle=135 MHz, active={statistics.mean(active):.0f} MHz (when >200 MHz)")

    print("\n=== Utilization Breakdown (R00, GPU 0) ===")
    utils_all = [r[1] for r in r00[0]]
    zero_pct = sum(1 for u in utils_all if u == 0) / len(utils_all) * 100
    low_pct = sum(1 for u in utils_all if 0 < u <= 20) / len(utils_all) * 100
    high_pct = sum(1 for u in utils_all if u > 20) / len(utils_all) * 100
    print(f"  0% util:       {zero_pct:.1f}% of samples (GPU truly idle)")
    print(f"  1-20% util:    {low_pct:.1f}% of samples (low-level kernel activity)")
    print(f"  >20% util:     {high_pct:.1f}% of samples (active compute)")
    print(f"  Mean util:     {statistics.mean(utils_all):.1f}%")
    print(f"  Peak util:     {max(utils_all):.0f}%")

    print(f"\nPlots saved to: {out_dir}")


if __name__ == '__main__':
    r00_path = os.path.join(BASE, 'R00_gpu_trace.csv')
    r01_path = os.path.join(BASE, 'R01_gpu_trace.csv')
    plot_comparison(r00_path, r01_path, BASE)
