"""
CPU Package Power (RAPL) and CPU Frequency plots for R00 vs R01.
"""
import collections
import statistics
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import numpy as np

BASE = r"c:\Users\Prodyut\Downloads\cstates_master"
NUM_CPUS = 32

# -----------------------------------------------------------------------
# RAPL parser
# Format per line: timestamp_ms socket_id energy_uj
# -----------------------------------------------------------------------
def parse_rapl(path):
    """Returns dict: socket_id -> list of (t_sec, power_w)"""
    by_socket = collections.defaultdict(list)
    with open(path) as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) != 3:
                continue
            ts_ms, sock, energy_uj = int(parts[0]), parts[1], int(parts[2])
            by_socket[sock].append((ts_ms, energy_uj))

    result = {}
    for sock, readings in by_socket.items():
        readings.sort()
        t0_ms = readings[0][0]
        times, powers = [], []
        for i in range(1, len(readings)):
            dt_ms = readings[i][0] - readings[i-1][0]
            de_uj = readings[i][1] - readings[i-1][1]
            if dt_ms <= 0:
                continue
            if de_uj < 0:
                # counter wrap - skip
                continue
            pwr_w = de_uj / 1e6 / (dt_ms / 1000.0)  # uJ -> J, ms -> s => W
            if 0 < pwr_w < 500:
                t_mid_sec = (readings[i][0] - t0_ms) / 1000.0
                times.append(t_mid_sec)
                powers.append(pwr_w)
        result[sock] = (times, powers)
    return result


# -----------------------------------------------------------------------
# CPU frequency parser
# Format per line: timestamp_ms cpu0_khz cpu1_khz ... cpu31_khz
# -----------------------------------------------------------------------
def parse_cpu_freq(path):
    """Returns: (times_sec, freq_per_cpu_ghz) where freq_per_cpu_ghz[i] is list for cpu i"""
    rows = []
    with open(path) as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) != NUM_CPUS + 1:
                continue
            ts_ms = int(parts[0])
            freqs_khz = [int(x) for x in parts[1:]]
            rows.append((ts_ms, freqs_khz))

    if not rows:
        return [], []

    t0 = rows[0][0]
    times = [(r[0] - t0) / 1000.0 for r in rows]
    freq_per_cpu = []
    for i in range(NUM_CPUS):
        freq_per_cpu.append([r[1][i] / 1e6 for r in rows])  # kHz -> GHz
    return times, freq_per_cpu


# -----------------------------------------------------------------------
# Aggregate frequencies: mean across all CPUs, and per-socket
# -----------------------------------------------------------------------
def aggregate_freq(times, freq_per_cpu):
    """Returns: mean_all, mean_sock0, mean_sock1 (one value per timestep)"""
    # Socket 0: CPUs 0-7 (physical), logical 0-15 with HT
    # Socket 1: CPUs 8-15 (physical), logical 16-31 with HT
    # On this Broadwell E5-2667 v4: 8 cores/socket, 2 threads -> 16 logical per socket
    # Logical CPUs 0-15 = socket 0, 16-31 = socket 1
    s0_cpus = list(range(0, 16))
    s1_cpus = list(range(16, 32))

    mean_all, mean_s0, mean_s1 = [], [], []
    for t_idx in range(len(times)):
        all_f = [freq_per_cpu[c][t_idx] for c in range(NUM_CPUS)]
        s0_f  = [freq_per_cpu[c][t_idx] for c in s0_cpus]
        s1_f  = [freq_per_cpu[c][t_idx] for c in s1_cpus]
        mean_all.append(statistics.mean(all_f))
        mean_s0.append(statistics.mean(s0_f))
        mean_s1.append(statistics.mean(s1_f))
    return mean_all, mean_s0, mean_s1


# -----------------------------------------------------------------------
# Main plot
# -----------------------------------------------------------------------
def main():
    # Load data
    r00_rapl = parse_rapl(os.path.join(BASE, 'R00_rapl_new.txt'))
    r01_rapl = parse_rapl(os.path.join(BASE, 'R01_rapl_new.txt'))

    r00_freq_times, r00_freq_per_cpu = parse_cpu_freq(os.path.join(BASE, 'R00_cpu_freq.txt'))
    r01_freq_times, r01_freq_per_cpu = parse_cpu_freq(os.path.join(BASE, 'R01_cpu_freq.txt'))

    r00_mean_freq, r00_s0_freq, r00_s1_freq = aggregate_freq(r00_freq_times, r00_freq_per_cpu)
    r01_mean_freq, r01_s0_freq, r01_s1_freq = aggregate_freq(r01_freq_times, r01_freq_per_cpu)

    # Combined package power: sum of socket 0 + socket 1
    def total_power(rapl):
        if '0' not in rapl or '1' not in rapl:
            return [], []
        t0_arr, p0 = rapl['0']
        t1_arr, p1 = rapl['1']
        # Align by nearest time
        times, total = [], []
        for i, t in enumerate(t0_arr):
            # Find closest t1 reading
            diffs = [abs(t - x) for x in t1_arr]
            j = diffs.index(min(diffs))
            if min(diffs) < 0.5:  # within 500ms
                times.append(t)
                total.append(p0[i] + p1[j])
        return times, total

    r00_t_total, r00_p_total = total_power(r00_rapl)
    r01_t_total, r01_p_total = total_power(r01_rapl)

    # Colors
    c00 = '#1565C0'   # blue = C6 off
    c01 = '#C62828'   # red  = C6 on
    c_s0 = '#1976D2'  # socket 0 freq
    c_s1 = '#7B1FA2'  # socket 1 freq

    # ===================================================================
    # Figure 1: CPU Package Power (R00 vs R01)
    # ===================================================================
    fig1, axes1 = plt.subplots(3, 1, figsize=(13, 12))
    fig1.suptitle("CPU Package Power (RAPL) — R00 (C6 Off) vs R01 (C6 On)\n"
                  "RL Workload: GRPO/TinyLlama, 15 steps, batch=4, 4× V100",
                  fontsize=12, fontweight='bold', y=0.99)

    # Panel 1: Total (socket 0 + socket 1)
    ax = axes1[0]
    if r00_p_total:
        ax.plot(r00_t_total, r00_p_total, color=c00, lw=1.2, alpha=0.85,
                label='R00: Default + C6 Off')
        # Smooth line
        if len(r00_p_total) > 5:
            from numpy.polynomial.polynomial import polyfit
            ax.plot(r00_t_total,
                    np.convolve(r00_p_total, np.ones(5)/5, mode='same'),
                    color=c00, lw=2.0, ls='--', alpha=0.6, label='R00 (smoothed)')
    if r01_p_total:
        ax.plot(r01_t_total, r01_p_total, color=c01, lw=1.2, alpha=0.85,
                label='R01: Default + C6 On')
        if len(r01_p_total) > 5:
            ax.plot(r01_t_total,
                    np.convolve(r01_p_total, np.ones(5)/5, mode='same'),
                    color=c01, lw=2.0, ls='--', alpha=0.6, label='R01 (smoothed)')
    ax.set_ylabel('Total CPU Power (W)\n(Socket 0 + Socket 1)', fontsize=10)
    ax.set_title('Total CPU Package Power', fontsize=11)
    ax.legend(fontsize=9, loc='upper left')
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)

    # Annotate mean values
    if r00_p_total:
        mid = len(r00_p_total)//2
        ax.annotate(f"R00 mean: {statistics.mean(r00_p_total):.1f}W",
                    xy=(r00_t_total[mid], statistics.mean(r00_p_total)),
                    xytext=(r00_t_total[mid]+3, statistics.mean(r00_p_total)+10),
                    fontsize=8, color=c00,
                    arrowprops=dict(arrowstyle='->', color=c00, lw=0.8))
    if r01_p_total:
        mid = len(r01_p_total)//2
        ax.annotate(f"R01 mean: {statistics.mean(r01_p_total):.1f}W",
                    xy=(r01_t_total[mid], statistics.mean(r01_p_total)),
                    xytext=(r01_t_total[mid]+3, statistics.mean(r01_p_total)-15),
                    fontsize=8, color=c01,
                    arrowprops=dict(arrowstyle='->', color=c01, lw=0.8))
    ax.set_xlabel('Time since start (s)', fontsize=10)

    # Panel 2: Socket 0 power
    ax = axes1[1]
    if '0' in r00_rapl:
        t, p = r00_rapl['0']
        ax.plot(t, p, color=c00, lw=1.2, alpha=0.85, label='R00: Socket 0')
        if len(p) > 5:
            ax.plot(t, np.convolve(p, np.ones(5)/5, mode='same'),
                    color=c00, lw=2.0, ls='--', alpha=0.6)
    if '0' in r01_rapl:
        t, p = r01_rapl['0']
        ax.plot(t, p, color=c01, lw=1.2, alpha=0.85, label='R01: Socket 0')
        if len(p) > 5:
            ax.plot(t, np.convolve(p, np.ones(5)/5, mode='same'),
                    color=c01, lw=2.0, ls='--', alpha=0.6)
    ax.set_ylabel('Power (W)', fontsize=10)
    ax.set_title('Socket 0 Package Power', fontsize=11)
    ax.legend(fontsize=9)
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)
    ax.set_xlabel('Time since start (s)', fontsize=10)

    # Panel 3: Socket 1 power
    ax = axes1[2]
    if '1' in r00_rapl:
        t, p = r00_rapl['1']
        ax.plot(t, p, color=c00, lw=1.2, alpha=0.85, label='R00: Socket 1')
        if len(p) > 5:
            ax.plot(t, np.convolve(p, np.ones(5)/5, mode='same'),
                    color=c00, lw=2.0, ls='--', alpha=0.6)
    if '1' in r01_rapl:
        t, p = r01_rapl['1']
        ax.plot(t, p, color=c01, lw=1.2, alpha=0.85, label='R01: Socket 1')
        if len(p) > 5:
            ax.plot(t, np.convolve(p, np.ones(5)/5, mode='same'),
                    color=c01, lw=2.0, ls='--', alpha=0.6)
    ax.set_ylabel('Power (W)', fontsize=10)
    ax.set_title('Socket 1 Package Power', fontsize=11)
    ax.legend(fontsize=9)
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)
    ax.set_xlabel('Time since start (s)', fontsize=10)

    plt.tight_layout(rect=[0, 0, 1, 0.97])
    out1 = os.path.join(BASE, 'cpu_power_r00_vs_r01.png')
    plt.savefig(out1, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"Saved: {out1}")

    # ===================================================================
    # Figure 2: CPU Frequency (per-socket mean, R00 vs R01)
    # ===================================================================
    fig2, axes2 = plt.subplots(3, 1, figsize=(13, 12))
    fig2.suptitle("CPU Clock Frequency (cpufreq scaling_cur_freq) — R00 vs R01\n"
                  "RL Workload: GRPO/TinyLlama, 15 steps, batch=4",
                  fontsize=12, fontweight='bold', y=0.99)

    # Panel 1: Mean across all 32 CPUs
    ax = axes2[0]
    ax.plot(r00_freq_times, r00_mean_freq, color=c00, lw=1.3, alpha=0.85,
            label='R00: C6 Off — all-CPU mean')
    ax.plot(r01_freq_times, r01_mean_freq, color=c01, lw=1.3, alpha=0.85,
            label='R01: C6 On — all-CPU mean')
    ax.axhline(3.2, color='gray', ls=':', lw=0.8, alpha=0.7, label='Base clock (3.2 GHz)')
    ax.axhline(3.6, color='purple', ls=':', lw=0.8, alpha=0.7, label='Max turbo (3.6 GHz)')
    ax.set_ylabel('Frequency (GHz)', fontsize=10)
    ax.set_title('Mean CPU Frequency (all 32 logical CPUs)', fontsize=11)
    ax.legend(fontsize=9)
    ax.set_ylim(0, 4.0)
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)
    ax.set_xlabel('Time since start (s)', fontsize=10)

    # Panel 2: Socket 0 mean frequency
    ax = axes2[1]
    ax.plot(r00_freq_times, r00_s0_freq, color=c00, lw=1.3, alpha=0.85,
            label='R00: C6 Off — Socket 0 mean')
    ax.plot(r01_freq_times, r01_s0_freq, color=c01, lw=1.3, alpha=0.85,
            label='R01: C6 On — Socket 0 mean')
    ax.axhline(3.2, color='gray', ls=':', lw=0.8, alpha=0.7)
    ax.axhline(3.6, color='purple', ls=':', lw=0.8, alpha=0.7)
    ax.set_ylabel('Frequency (GHz)', fontsize=10)
    ax.set_title('Socket 0 Mean Frequency (CPUs 0–15)', fontsize=11)
    ax.legend(fontsize=9)
    ax.set_ylim(0, 4.0)
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)
    ax.set_xlabel('Time since start (s)', fontsize=10)

    # Panel 3: Socket 1 mean frequency
    ax = axes2[2]
    ax.plot(r00_freq_times, r00_s1_freq, color=c00, lw=1.3, alpha=0.85,
            label='R00: C6 Off — Socket 1 mean')
    ax.plot(r01_freq_times, r01_s1_freq, color=c01, lw=1.3, alpha=0.85,
            label='R01: C6 On — Socket 1 mean')
    ax.axhline(3.2, color='gray', ls=':', lw=0.8, alpha=0.7, label='Base (3.2 GHz)')
    ax.axhline(3.6, color='purple', ls=':', lw=0.8, alpha=0.7, label='Max turbo (3.6 GHz)')
    ax.set_ylabel('Frequency (GHz)', fontsize=10)
    ax.set_title('Socket 1 Mean Frequency (CPUs 16–31)', fontsize=11)
    ax.legend(fontsize=9)
    ax.set_ylim(0, 4.0)
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)
    ax.set_xlabel('Time since start (s)', fontsize=10)

    plt.tight_layout(rect=[0, 0, 1, 0.97])
    out2 = os.path.join(BASE, 'cpu_freq_r00_vs_r01.png')
    plt.savefig(out2, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"Saved: {out2}")

    # ===================================================================
    # Figure 3: Combined heatmap — per-CPU frequency over time (R00)
    # ===================================================================
    fig3, axes3 = plt.subplots(1, 2, figsize=(16, 8))
    fig3.suptitle("Per-CPU Frequency Heatmap (GHz) — All 32 CPUs × Time\n"
                  "Left: R00 (C6 Off) | Right: R01 (C6 On)",
                  fontsize=12, fontweight='bold')

    for ax, freq_times, freq_per_cpu, title in [
        (axes3[0], r00_freq_times, r00_freq_per_cpu, 'R00: C6 Off'),
        (axes3[1], r01_freq_times, r01_freq_per_cpu, 'R01: C6 On'),
    ]:
        # Build matrix: rows=CPUs, cols=time
        matrix = np.array([[freq_per_cpu[c][t] for t in range(len(freq_times))]
                           for c in range(NUM_CPUS)])
        im = ax.imshow(matrix, aspect='auto', origin='lower',
                       cmap='RdYlGn',
                       vmin=1.2, vmax=3.6,
                       extent=[freq_times[0] if freq_times else 0,
                                freq_times[-1] if freq_times else 80,
                                0, NUM_CPUS])
        ax.set_xlabel('Time since start (s)', fontsize=10)
        ax.set_ylabel('Logical CPU Index', fontsize=10)
        ax.set_title(title, fontsize=11, fontweight='bold')
        ax.axhline(16, color='white', lw=1.5, ls='--', alpha=0.7)  # socket boundary
        ax.text(2, 4, 'Socket 0\n(CPUs 0–15)', color='white', fontsize=8,
                fontweight='bold', va='bottom')
        ax.text(2, 18, 'Socket 1\n(CPUs 16–31)', color='white', fontsize=8,
                fontweight='bold', va='bottom')
        plt.colorbar(im, ax=ax, label='Frequency (GHz)')

    plt.tight_layout()
    out3 = os.path.join(BASE, 'cpu_freq_heatmap_r00_vs_r01.png')
    plt.savefig(out3, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"Saved: {out3}")

    # ===================================================================
    # Print stats
    # ===================================================================
    print("\n=== CPU Power Stats ===")
    for label, rapl in [('R00 (C6 Off)', r00_rapl), ('R01 (C6 On)', r01_rapl)]:
        if '0' in rapl and '1' in rapl:
            _, p0 = rapl['0']
            _, p1 = rapl['1']
            total = [a + b for a, b in zip(p0[:len(p1)], p1[:len(p0)])]
            print(f"  {label}:")
            print(f"    Socket 0: mean={statistics.mean(p0):.1f}W  peak={max(p0):.1f}W")
            print(f"    Socket 1: mean={statistics.mean(p1):.1f}W  peak={max(p1):.1f}W")
            print(f"    Total:    mean={statistics.mean(total):.1f}W  peak={max(total):.1f}W")

    print("\n=== CPU Frequency Stats ===")
    for label, times, mean_f, s0_f, s1_f in [
        ('R00 (C6 Off)', r00_freq_times, r00_mean_freq, r00_s0_freq, r00_s1_freq),
        ('R01 (C6 On)',  r01_freq_times, r01_mean_freq, r01_s0_freq, r01_s1_freq),
    ]:
        if times:
            print(f"  {label}:")
            print(f"    All CPUs mean: {statistics.mean(mean_f):.3f} GHz  min={min(mean_f):.3f}  max={max(mean_f):.3f}")
            print(f"    Socket 0 mean: {statistics.mean(s0_f):.3f} GHz")
            print(f"    Socket 1 mean: {statistics.mean(s1_f):.3f} GHz")


if __name__ == '__main__':
    main()
