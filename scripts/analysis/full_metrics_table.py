"""
full_metrics_table.py
Generates 8 metric tables (4 workloads x 2 C-state configs).

Metrics per table:
  Runtime, C-state residency (POLL/C1/C1E/C3/C6),
  GPU util / power / SM-freq / memory,
  CPU power (socket 0, socket 1, total), CPU frequency (all / skt0 / skt1)
"""

import collections, json, os, statistics, tarfile

BASE      = r"c:\Users\Prodyut\Downloads\cstates_master\raw_traces"
RL_TAR    = r"c:\Users\Prodyut\Downloads\cstates_master\experiments\rl\rl_2x2_results.tar.gz"
NUM_CPUS  = 32
N_GPU     = 4


# ─────────────────────────────────────────────────────────────────
# Parsers
# ─────────────────────────────────────────────────────────────────

def parse_rapl(text):
    by_sock = collections.defaultdict(list)
    for line in text.splitlines():
        p = line.strip().split()
        if len(p) != 3: continue
        try: ts, sock, ej = int(p[0]), p[1], int(p[2])
        except ValueError: continue
        by_sock[sock].append((ts, ej))
    result = {}
    for sock, readings in by_sock.items():
        readings.sort()
        times, powers = [], []
        for i in range(1, len(readings)):
            dt = readings[i][0] - readings[i-1][0]
            de = readings[i][1] - readings[i-1][1]
            if dt <= 0 or de < 0: continue
            w = de / 1e6 / (dt / 1000.0)
            if 0 < w < 500:
                times.append((readings[i][0] - readings[0][0]) / 1000.0)
                powers.append(w)
        result[sock] = (times, powers)
    return result


def rapl_stats(rapl):
    s = {}
    for sock in ('0', '1'):
        if sock not in rapl or not rapl[sock][1]:
            s[sock] = (0, 0, 0)
            continue
        _, p = rapl[sock]
        s[sock] = (round(statistics.mean(p), 1),
                   round(max(p), 1),
                   round(statistics.stdev(p) if len(p) > 1 else 0, 1))
    p0 = rapl.get('0', ([], []))[1]
    p1 = rapl.get('1', ([], []))[1]
    if p0 and p1:
        min_len = min(len(p0), len(p1))
        total = [p0[i] + p1[i] for i in range(min_len)]
        s['total'] = (round(statistics.mean(total), 1),
                      round(max(total), 1),
                      round(statistics.stdev(total) if len(total) > 1 else 0, 1))
    else:
        s['total'] = (0, 0, 0)
    return s


def parse_gpu(text):
    """Handles both 6-col (no temp) and 7-col (with temp) nvidia-smi CSV formats."""
    rows = []
    has_temp = None
    for line in text.splitlines():
        line = line.strip()
        if not line: continue
        if line.startswith('index'):
            # Detect column layout from header
            cols = [c.strip() for c in line.split(',')]
            has_temp = any('temperature' in c for c in cols)
            continue
        p = [x.strip() for x in line.split(',')]
        if len(p) < 6: continue
        try:
            idx   = int(p[0])
            util  = float(p[2].replace(' %', ''))
            power = float(p[3].replace(' W', ''))
            if has_temp:   # 7-col: idx, ts, util, power, temp, freq, mem
                freq = float(p[5].replace(' MHz', ''))
                mem  = float(p[6].replace(' MiB', ''))
            else:          # 6-col: idx, ts, util, power, freq, mem
                freq = float(p[4].replace(' MHz', ''))
                mem  = float(p[5].replace(' MiB', ''))
            rows.append((idx, util, power, freq, mem))
        except (ValueError, IndexError): continue
    return rows


def gpu_stats(rows, n_gpu=N_GPU):
    if not rows: return {}
    total = len(rows)
    n_steps = total // n_gpu
    utils, powers, freqs, mems = [], [], [], []
    for step in range(n_steps):
        sl = rows[step*n_gpu:(step+1)*n_gpu]
        utils.append(statistics.mean(r[1] for r in sl))
        powers.append(sum(r[2] for r in sl))          # total across all GPUs
        freqs.append(statistics.mean(r[3] for r in sl))
        mems.append(sum(r[4] for r in sl))
    def _s(lst): return (round(statistics.mean(lst), 1),
                         round(max(lst), 1),
                         round(statistics.stdev(lst) if len(lst) > 1 else 0, 1))
    return {'util':  _s(utils),
            'power': _s(powers),
            'freq':  _s(freqs),
            'mem':   _s(mems)}


def parse_cpu_freq(text):
    rows = []
    for line in text.splitlines():
        p = line.strip().split()
        if len(p) != NUM_CPUS + 1: continue
        try: rows.append([int(x) for x in p[1:]])
        except ValueError: continue
    return rows


def cpu_freq_stats(rows):
    if not rows: return {}
    s0 = list(range(0, 16))
    s1 = list(range(16, 32))
    all_f = [statistics.mean(r[c]/1e6 for c in range(NUM_CPUS)) for r in rows]
    f0    = [statistics.mean(r[c]/1e6 for c in s0) for r in rows]
    f1    = [statistics.mean(r[c]/1e6 for c in s1) for r in rows]
    def _s(lst): return (round(statistics.mean(lst), 3),
                         round(max(lst), 3),
                         round(statistics.stdev(lst) if len(lst) > 1 else 0, 3))
    return {'all': _s(all_f), 'skt0': _s(f0), 'skt1': _s(f1)}


def cstate_from_delta_json(data):
    return {k: round(v, 2) for k, v in data.get('state_pct', {}).items()}


def cstate_from_pre_post(pre_json_str, post_json_str):
    pre  = json.loads(pre_json_str)
    post = json.loads(post_json_str)
    delta_t = collections.defaultdict(int)
    for cpu, states in pre['cpus'].items():
        post_cpu = post['cpus'].get(cpu, {})
        for state, pv in states.items():
            pv2 = post_cpu.get(state, {})
            dt = pv2.get('time_us', 0) - pv.get('time_us', 0)
            if dt > 0: delta_t[state] += dt
    total = sum(delta_t.values())
    if total == 0: return {}
    return {k: round(100.0 * v / total, 2) for k, v in sorted(delta_t.items())}


def _mean_std(vals, key, sub=None):
    """Extract key (optionally sub-key) from list of dicts and compute mean±std."""
    nums = []
    for v in vals:
        x = v.get(key)
        if x is None: continue
        if sub is not None: x = x[0] if sub == 'mean' else x[1] if sub == 'peak' else x
        nums.append(x[0] if isinstance(x, tuple) else x)
    if not nums: return (0.0, 0.0)
    return (round(statistics.mean(nums), 2),
            round(statistics.stdev(nums) if len(nums) > 1 else 0.0, 2))


# ─────────────────────────────────────────────────────────────────
# Load all data for a workload+cstate from flat directory
# ─────────────────────────────────────────────────────────────────

def load_from_dirs(workload, cstate):
    """GAN / GNN / VLLM — data lives under BASE/WL_cstate_trialN/"""
    prefix = workload + '_' + cstate + '_trial'
    dirs = sorted([
        os.path.join(BASE, d)
        for d in os.listdir(BASE)
        if d.startswith(prefix) and os.path.isdir(os.path.join(BASE, d))
    ])
    records = []
    for d in dirs:
        rec = {}
        # Runtime
        sp = os.path.join(d, 'run_summary.json')
        if os.path.exists(sp):
            rec['elapsed_s'] = json.load(open(sp)).get('elapsed_s', 0)
        # C-state
        pre_p  = os.path.join(d, 'cstate_pre.json')
        post_p = os.path.join(d, 'cstate_post.json')
        if os.path.exists(pre_p) and os.path.exists(post_p):
            rec['cstate'] = cstate_from_pre_post(
                open(pre_p).read(), open(post_p).read())
        # GPU
        gp = os.path.join(d, 'gpu_trace.csv')
        if os.path.exists(gp):
            rec['gpu'] = gpu_stats(parse_gpu(open(gp).read()))
        # RAPL
        rp = os.path.join(d, 'rapl_trace.txt')
        if os.path.exists(rp):
            rec['rapl'] = rapl_stats(parse_rapl(open(rp).read()))
        # CPU freq
        fp = os.path.join(d, 'cpu_freq_trace.txt')
        if os.path.exists(fp):
            rec['cpufreq'] = cpu_freq_stats(parse_cpu_freq(open(fp).read()))
        records.append(rec)
    return records


def load_from_rl_tar(cstate):
    """RL — data lives inside the .tar.gz."""
    prefix = 'R00_default_c6off' if cstate == 'c6off' else 'R01_default_c6on'
    records = []
    with tarfile.open(RL_TAR) as tf:
        # Find matching subdirs
        run_dirs = sorted(set(
            m.name.rsplit('/', 1)[0]
            for m in tf.getmembers()
            if '/' in m.name and prefix in m.name
        ))
        for rdir in run_dirs:
            rec = {}
            def _read(fname):
                try:
                    f = tf.extractfile(rdir + '/' + fname)
                    return f.read().decode() if f else None
                except KeyError: return None

            # Runtime
            rs = _read('run_summary.json')
            if rs:
                rec['elapsed_s'] = json.loads(rs).get('elapsed_s', 0)
            # C-state
            cd = _read('cstate_delta.json')
            if cd:
                rec['cstate'] = cstate_from_delta_json(json.loads(cd))
            # GPU from tarball (has temperature column — handled by parse_gpu)
            gt = _read('gpu_trace.csv')
            if gt:
                rec['gpu'] = gpu_stats(parse_gpu(gt))
            records.append(rec)

    # For RL RAPL + CPU freq, use the dedicated power-freq-monitor run traces
    rl_dir = os.path.join(BASE, 'rl')
    tag = 'R00' if cstate == 'c6off' else 'R01'
    rapl_p   = os.path.join(rl_dir, tag + '_rapl.txt')
    freq_p   = os.path.join(rl_dir, tag + '_cpu_freq.txt')
    gpu_p    = os.path.join(rl_dir, tag + '_gpu_trace.csv')
    rapl_data = rapl_stats(parse_rapl(open(rapl_p).read()))             if os.path.exists(rapl_p) else {}
    freq_data = cpu_freq_stats(parse_cpu_freq(open(freq_p).read()))     if os.path.exists(freq_p) else {}
    # GPU: prefer the 6-col trace from power-monitor run (more reliable)
    gpu_data  = gpu_stats(parse_gpu(open(gpu_p).read()))                if os.path.exists(gpu_p) else {}
    for rec in records:
        rec['rapl']    = rapl_data
        rec['cpufreq'] = freq_data
        if gpu_data:
            rec['gpu'] = gpu_data

    return records


# ─────────────────────────────────────────────────────────────────
# Aggregate list of records → single summary dict
# ─────────────────────────────────────────────────────────────────

def aggregate(records):
    if not records: return {}
    out = {}

    # Runtime
    rt = [r['elapsed_s'] for r in records if 'elapsed_s' in r]
    if rt:
        out['runtime_mean'] = round(statistics.mean(rt), 1)
        out['runtime_std']  = round(statistics.stdev(rt) if len(rt) > 1 else 0.0, 1)

    # C-state residency — average across trials
    cs_names = ['POLL', 'C1', 'C1E', 'C3', 'C6']
    cs_all = [r['cstate'] for r in records if r.get('cstate')]
    if cs_all:
        out['cstate'] = {}
        for name in cs_names:
            vals = [cs.get(name, 0) for cs in cs_all]
            out['cstate'][name] = round(statistics.mean(vals), 2)

    # GPU metrics
    gpu_all = [r['gpu'] for r in records if r.get('gpu')]
    if gpu_all:
        out['gpu'] = {}
        for metric in ('util', 'power', 'freq', 'mem'):
            means = [g[metric][0] for g in gpu_all if metric in g]
            peaks = [g[metric][1] for g in gpu_all if metric in g]
            if means:
                out['gpu'][metric + '_mean'] = round(statistics.mean(means), 1)
                out['gpu'][metric + '_mean_std'] = round(statistics.stdev(means) if len(means)>1 else 0, 1)
                out['gpu'][metric + '_peak'] = round(statistics.mean(peaks), 1)

    # RAPL
    rapl_all = [r['rapl'] for r in records if r.get('rapl')]
    if rapl_all:
        out['rapl'] = {}
        for sock in ('0', '1', 'total'):
            means = [ra[sock][0] for ra in rapl_all if sock in ra]
            peaks = [ra[sock][1] for ra in rapl_all if sock in ra]
            if means:
                key = 'skt' + sock if sock in ('0','1') else sock
                out['rapl'][key + '_mean'] = round(statistics.mean(means), 1)
                out['rapl'][key + '_std']  = round(statistics.stdev(means) if len(means)>1 else 0, 1)
                out['rapl'][key + '_peak'] = round(statistics.mean(peaks), 1)

    # CPU freq
    freq_all = [r['cpufreq'] for r in records if r.get('cpufreq')]
    if freq_all:
        out['cpufreq'] = {}
        for band in ('all', 'skt0', 'skt1'):
            vals = [f[band][0] for f in freq_all if band in f]
            if vals:
                out['cpufreq'][band + '_mean'] = round(statistics.mean(vals), 3)
                out['cpufreq'][band + '_std']  = round(statistics.stdev(vals) if len(vals)>1 else 0, 3)

    return out


# ─────────────────────────────────────────────────────────────────
# Pretty table printer
# ─────────────────────────────────────────────────────────────────

def fmt(val, std=None, unit=''):
    if val == 0 and std == 0: return 'n/a'
    s = str(val) + unit
    if std is not None and std > 0:
        s += ' ±' + str(std)
    return s


def print_table(workload_label, c6off, c6on):
    W = 26

    def row(label, off_val, on_val, unit=''):
        print(f'  {label:<{W}} {off_val:<20} {on_val:<20}')

    def sep():
        print('  ' + '-'*68)

    print()
    print('=' * 72)
    print(f'  {workload_label}')
    print('=' * 72)
    print(f'  {"Metric":<{W}} {"C6 OFF":<20} {"C6 ON":<20}')
    sep()

    # ── Runtime ──
    rt_off = fmt(c6off.get('runtime_mean',0), c6off.get('runtime_std'), 's')
    rt_on  = fmt(c6on.get('runtime_mean',0),  c6on.get('runtime_std'),  's')
    if c6off.get('runtime_mean',0) and c6on.get('runtime_mean',0):
        delta = round((c6off['runtime_mean'] - c6on['runtime_mean']) / c6off['runtime_mean'] * 100, 1)
        delta_s = f'  ({delta:+.1f}%)' if delta else ''
    else:
        delta_s = ''
    print(f'  {"Runtime (wall clock)":<{W}} {rt_off:<20} {rt_on + delta_s:<20}')
    sep()

    # ── C-state residency ──
    cs_off = c6off.get('cstate', {})
    cs_on  = c6on.get('cstate', {})
    print(f'  {"C-STATE RESIDENCY":}')
    for name in ['POLL', 'C1', 'C1E', 'C3', 'C6']:
        v_off = fmt(cs_off.get(name, 0.0), unit='%')
        v_on  = fmt(cs_on.get(name, 0.0),  unit='%')
        print(f'  {"  " + name:<{W}} {v_off:<20} {v_on:<20}')
    sep()

    # ── GPU metrics ──
    g_off = c6off.get('gpu', {})
    g_on  = c6on.get('gpu', {})
    print(f'  {"GPU METRICS (4x V100)":}')
    print(f'  {"  Utilization (mean)":<{W}} {fmt(g_off.get("util_mean",0), g_off.get("util_mean_std"), "%"):<20} {fmt(g_on.get("util_mean",0), g_on.get("util_mean_std"), "%"):<20}')
    print(f'  {"  Utilization (peak)":<{W}} {fmt(g_off.get("util_peak",0), unit="%"):<20} {fmt(g_on.get("util_peak",0), unit="%"):<20}')
    print(f'  {"  Power draw (mean)":<{W}} {fmt(g_off.get("power_mean",0), g_off.get("power_mean_std"), "W"):<20} {fmt(g_on.get("power_mean",0), g_on.get("power_mean_std"), "W"):<20}')
    print(f'  {"  Power draw (peak)":<{W}} {fmt(g_off.get("power_peak",0), unit="W"):<20} {fmt(g_on.get("power_peak",0), unit="W"):<20}')
    print(f'  {"  SM clock (mean)":<{W}} {fmt(g_off.get("freq_mean",0), g_off.get("freq_mean_std"), " MHz"):<20} {fmt(g_on.get("freq_mean",0), g_on.get("freq_mean_std"), " MHz"):<20}')
    print(f'  {"  SM clock (peak)":<{W}} {fmt(g_off.get("freq_peak",0), unit=" MHz"):<20} {fmt(g_on.get("freq_peak",0), unit=" MHz"):<20}')
    print(f'  {"  VRAM used (mean)":<{W}} {fmt(g_off.get("mem_mean",0), unit=" MiB"):<20} {fmt(g_on.get("mem_mean",0), unit=" MiB"):<20}')
    sep()

    # ── CPU power (RAPL) ──
    r_off = c6off.get('rapl', {})
    r_on  = c6on.get('rapl', {})
    print(f'  {"CPU POWER (RAPL)":}')
    print(f'  {"  Socket 0 (mean)":<{W}} {fmt(r_off.get("skt0_mean",0), r_off.get("skt0_std"), "W"):<20} {fmt(r_on.get("skt0_mean",0), r_on.get("skt0_std"), "W"):<20}')
    print(f'  {"  Socket 0 (peak)":<{W}} {fmt(r_off.get("skt0_peak",0), unit="W"):<20} {fmt(r_on.get("skt0_peak",0), unit="W"):<20}')
    print(f'  {"  Socket 1 (mean)":<{W}} {fmt(r_off.get("skt1_mean",0), r_off.get("skt1_std"), "W"):<20} {fmt(r_on.get("skt1_mean",0), r_on.get("skt1_std"), "W"):<20}')
    print(f'  {"  Socket 1 (peak)":<{W}} {fmt(r_off.get("skt1_peak",0), unit="W"):<20} {fmt(r_on.get("skt1_peak",0), unit="W"):<20}')
    print(f'  {"  Total CPU (mean)":<{W}} {fmt(r_off.get("total_mean",0), r_off.get("total_std"), "W"):<20} {fmt(r_on.get("total_mean",0), r_on.get("total_std"), "W"):<20}')
    print(f'  {"  Total CPU (peak)":<{W}} {fmt(r_off.get("total_peak",0), unit="W"):<20} {fmt(r_on.get("total_peak",0), unit="W"):<20}')
    # Power delta
    if r_off.get('total_mean',0) and r_on.get('total_mean',0):
        saved = round(r_off['total_mean'] - r_on['total_mean'], 1)
        saved_pct = round(saved / r_off['total_mean'] * 100, 1)
        print(f'  {"  CPU power saved":<{W}} {"":<20} {str(saved)+"W ("+str(saved_pct)+"%)"}')
    sep()

    # ── CPU frequency ──
    f_off = c6off.get('cpufreq', {})
    f_on  = c6on.get('cpufreq', {})
    print(f'  {"CPU FREQUENCY":}')
    print(f'  {"  All CPUs (mean)":<{W}} {fmt(f_off.get("all_mean",0), f_off.get("all_std"), " GHz"):<20} {fmt(f_on.get("all_mean",0), f_on.get("all_std"), " GHz"):<20}')
    print(f'  {"  Socket 0 (mean)":<{W}} {fmt(f_off.get("skt0_mean",0), unit=" GHz"):<20} {fmt(f_on.get("skt0_mean",0), unit=" GHz"):<20}')
    print(f'  {"  Socket 1 (mean)":<{W}} {fmt(f_off.get("skt1_mean",0), unit=" GHz"):<20} {fmt(f_on.get("skt1_mean",0), unit=" GHz"):<20}')
    print('=' * 72)


# ─────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────

def main():
    print()
    print('#' * 72)
    print('#  FULL METRICS TABLES — All 4 Workloads × 2 C-State Configs')
    print('#  Hardware: 2× Xeon E5-2667 v4 + 4× Tesla V100-SXM2-16GB')
    print('#  Experiment: C6 disabled (c6off) vs C6 enabled (c6on), 3 trials each')
    print('#' * 72)

    workloads = [
        ('RL',   'RL (GRPO / TinyLlama-1.1B)',            'rl'),
        ('GAN',  'GAN (WGAN-GP / CIFAR-10)',               'GAN'),
        ('GNN',  'GNN (GraphSAGE / ogbn-products)',        'GNN'),
        ('VLLM', 'vLLM Inference (TinyLlama, rate=3 req/s)', 'VLLM'),
    ]

    all_results = {}

    for key, label, prefix in workloads:
        if key == 'RL':
            recs_off = load_from_rl_tar('c6off')
            recs_on  = load_from_rl_tar('c6on')
        else:
            recs_off = load_from_dirs(prefix, 'c6off')
            recs_on  = load_from_dirs(prefix, 'c6on')

        agg_off = aggregate(recs_off)
        agg_on  = aggregate(recs_on)
        all_results[key] = {'c6off': agg_off, 'c6on': agg_on}
        print_table(label, agg_off, agg_on)

    # Summary comparison table at the end
    print()
    print('=' * 72)
    print('  CROSS-WORKLOAD SUMMARY')
    print('=' * 72)
    W = 20
    print(f'  {"Workload":<{W}} {"C6-off runtime":<18} {"C6-on runtime":<18} {"Perf delta":<12} {"CPU pwr saved":<14} {"C6 residency on"}')
    print('  ' + '-'*88)
    for key, label, _ in workloads:
        d = all_results[key]
        off = d['c6off']
        on  = d['c6on']
        rt_off = off.get('runtime_mean', 0)
        rt_on  = on.get('runtime_mean', 0)
        delta  = round((rt_off - rt_on) / rt_off * 100, 1) if rt_off else 0
        pwr_off = off.get('rapl', {}).get('total_mean', 0)
        pwr_on  = on.get('rapl', {}).get('total_mean', 0)
        pwr_saved = round(pwr_off - pwr_on, 1) if pwr_off and pwr_on else 0
        c6_res = on.get('cstate', {}).get('C6', 0)
        print(f'  {key:<{W}} {str(rt_off)+"s":<18} {str(rt_on)+"s":<18} {str(delta)+"%":<12} {str(pwr_saved)+"W":<14} {str(c6_res)+"%"}')
    print('=' * 72)
    print()
    print('  Notes:')
    print('  - Perf delta = (C6off_time - C6on_time) / C6off_time * 100;')
    print('    positive = C6-on is faster; negative = C6-on is slower')
    print('  - GPU power is TOTAL across all 4 V100s')
    print('  - CPU power is package power (RAPL) for both sockets combined')
    print('  - CPU frequency is scaling_cur_freq (mean across all 32 logical CPUs)')
    print('  - C-state residency is averaged over all CPUs and all trials')
    print('  - RL RAPL/freq from dedicated power-monitor run (1 trial);')
    print('    RL C-state/runtime/GPU from 2x2 experiment (3 trials)')


if __name__ == '__main__':
    main()
