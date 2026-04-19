#!/bin/bash
# Collect and summarize all experiment results
RESULTS_BASE="/proj/cpu-utilization-PG0/exp/rl_2x2_20260416_223938"
SUMMARY="$RESULTS_BASE/SUMMARY.txt"
JSON_SUMMARY="$RESULTS_BASE/all_results.json"

echo "============================================================" | tee "$SUMMARY"
echo "RL 2x2 EXPERIMENT RESULTS SUMMARY" | tee -a "$SUMMARY"
echo "Date: $(date)" | tee -a "$SUMMARY"
echo "Platform: $(hostname) | Kernel: $(uname -r)" | tee -a "$SUMMARY"
echo "CPU: $(grep 'model name' /proc/cpuinfo | head -1 | cut -d: -f2 | xargs)" | tee -a "$SUMMARY"
echo "GPU: $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1) x$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | wc -l)" | tee -a "$SUMMARY"
echo "============================================================" | tee -a "$SUMMARY"

# Initialize JSON array
echo "[" > "$JSON_SUMMARY"
first=true

for config_dir in "$RESULTS_BASE"/R*_trial*; do
    if [ ! -d "$config_dir" ]; then continue; fi
    config_name=$(basename "$config_dir")
    
    # Read run summary
    summary_file="$config_dir/run_summary.json"
    meta_file="$config_dir/metadata.json"
    cstate_file="$config_dir/cstate_delta.json"
    
    if [ ! -f "$summary_file" ]; then
        echo "WARNING: No run_summary.json in $config_name" | tee -a "$SUMMARY"
        continue
    fi
    
    # Extract key metrics
    elapsed=$(python3 -c "import json; d=json.load(open('$summary_file')); print(round(d.get('elapsed_s',0),2))")
    steps_s=$(python3 -c "import json; d=json.load(open('$summary_file')); print(round(d.get('steps_per_s',0),4))")
    
    # Extract C-state percentages
    if [ -f "$cstate_file" ]; then
        c1e_pct=$(python3 -c "import json; d=json.load(open('$cstate_file')); print(round(d['state_pct'].get('C1E',0),2))")
        c3_pct=$(python3 -c "import json; d=json.load(open('$cstate_file')); print(round(d['state_pct'].get('C3',0),2))")
        c6_pct=$(python3 -c "import json; d=json.load(open('$cstate_file')); print(round(d['state_pct'].get('C6',0),2))")
        poll_pct=$(python3 -c "import json; d=json.load(open('$cstate_file')); print(round(d['state_pct'].get('POLL',0),2))")
        c1_pct=$(python3 -c "import json; d=json.load(open('$cstate_file')); print(round(d['state_pct'].get('C1',0),2))")
    else
        c1e_pct="N/A"; c3_pct="N/A"; c6_pct="N/A"; poll_pct="N/A"; c1_pct="N/A"
    fi
    
    # Extract GPU stats from gpu_trace.csv
    if [ -f "$config_dir/gpu_trace.csv" ]; then
        gpu_util=$(python3 - << PYEOF
import csv, statistics
rows = []
try:
    with open('$config_dir/gpu_trace.csv') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                util = float(row.get('utilization.gpu [%]', row.get('utilization.gpu', '0')).strip().replace('%',''))
                rows.append(util)
            except: pass
if rows:
    print(round(statistics.mean(rows), 1))
else:
    print('N/A')
PYEOF
)
        gpu_power=$(python3 - << PYEOF
import csv, statistics
rows = []
try:
    with open('$config_dir/gpu_trace.csv') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                pwr = float(row.get('power.draw [W]', row.get('power.draw', '0')).strip().replace('W',''))
                if pwr > 0:
                    rows.append(pwr)
            except: pass
if rows:
    print(round(statistics.mean(rows), 1))
else:
    print('N/A')
PYEOF
)
    else
        gpu_util="N/A"; gpu_power="N/A"
    fi
    
    # Extract CPU package power from RAPL
    if [ -f "$config_dir/rapl_trace.txt" ]; then
        cpu_power=$(python3 - << PYEOF
entries = {}
try:
    with open('$config_dir/rapl_trace.txt') as f:
        lines = f.readlines()
    
    # Parse: timestamp pkg_id energy_uj
    by_pkg = {}
    for line in lines:
        parts = line.strip().split()
        if len(parts) == 3:
            ts, pkg, energy = parts
            if pkg not in by_pkg:
                by_pkg[pkg] = []
            by_pkg[pkg].append((int(ts), int(energy)))
    
    total_power = 0
    count = 0
    for pkg, readings in by_pkg.items():
        if ':' in pkg or pkg.startswith('0'):  # package-level only
            if len(readings) > 2:
                # Compute power from consecutive readings
                for i in range(1, len(readings)):
                    dt_ms = readings[i][0] - readings[i-1][0]
                    de_uj = readings[i][1] - readings[i-1][1]
                    if dt_ms > 0 and de_uj >= 0:
                        power_w = de_uj / 1000.0 / (dt_ms / 1000.0)
                        if 0 < power_w < 500:  # sanity check
                            total_power += power_w
                            count += 1
    
    if count > 0:
        print(round(total_power / count, 1))
    else:
        print('N/A')
except Exception as e:
    print('N/A')
PYEOF
)
    else
        cpu_power="N/A"
    fi
    
    echo "" | tee -a "$SUMMARY"
    echo "--- $config_name ---" | tee -a "$SUMMARY"
    echo "  elapsed_s:       $elapsed" | tee -a "$SUMMARY"
    echo "  steps/s:         $steps_s" | tee -a "$SUMMARY"
    echo "  C-state %: POLL=$poll_pct C1=$c1_pct C1E=$c1e_pct C3=$c3_pct C6=$c6_pct" | tee -a "$SUMMARY"
    echo "  GPU util (avg):  $gpu_util %" | tee -a "$SUMMARY"
    echo "  GPU power (avg): $gpu_power W" | tee -a "$SUMMARY"
    echo "  CPU pkg power:   $cpu_power W" | tee -a "$SUMMARY"
    
    # Add to JSON
    if [ "$first" != "true" ]; then echo "," >> "$JSON_SUMMARY"; fi
    first=false
    cat >> "$JSON_SUMMARY" << EOF
  {
    "run_id": "$config_name",
    "elapsed_s": $elapsed,
    "steps_per_s": $steps_s,
    "c_state_pct": {
      "POLL": $poll_pct,
      "C1": $c1_pct,
      "C1E": $c1e_pct,
      "C3": $c3_pct,
      "C6": $c6_pct
    },
    "avg_gpu_util_pct": "$gpu_util",
    "avg_gpu_power_w": "$gpu_power",
    "avg_cpu_pkg_power_w": "$cpu_power"
  }
EOF
done

echo "" >> "$JSON_SUMMARY"
echo "]" >> "$JSON_SUMMARY"

echo "" | tee -a "$SUMMARY"
echo "============================================================" | tee -a "$SUMMARY"
echo "AGGREGATED STATISTICS (mean ± std per config)" | tee -a "$SUMMARY"
echo "============================================================" | tee -a "$SUMMARY"

python3 - << PYEOF | tee -a "$SUMMARY"
import json, statistics, collections

with open("$JSON_SUMMARY") as f:
    data = json.load(f)

# Group by config (strip _trialN suffix)
groups = collections.defaultdict(list)
for run in data:
    config = '_'.join(run['run_id'].split('_')[:-1])  # remove _trialN
    groups[config].append(run)

configs_order = ['R00_default_c6off', 'R01_default_c6on', 'R10_pinned_c6off', 'R11_pinned_c6on']

print(f"\n{'Config':<25} {'Runtime (s)':<20} {'Steps/s':<20} {'C6 %':<15} {'C1E %':<15} {'GPU Util %'}")
print("-" * 110)

for config in configs_order:
    if config not in groups:
        continue
    runs = groups[config]
    
    def fmt_metric(vals, key, sub=None):
        vs = []
        for r in runs:
            try:
                v = r[key] if sub is None else r[key][sub]
                if v != "N/A":
                    vs.append(float(v))
            except: pass
        if vs:
            mean = statistics.mean(vs)
            std = statistics.stdev(vs) if len(vs) > 1 else 0
            return f"{mean:.3f} ± {std:.3f}"
        return "N/A"
    
    runtime = fmt_metric(runs, 'elapsed_s')
    steps_s = fmt_metric(runs, 'steps_per_s')
    c6 = fmt_metric(runs, 'c_state_pct', 'C6')
    c1e = fmt_metric(runs, 'c_state_pct', 'C1E')
    gpu = fmt_metric(runs, 'avg_gpu_util_pct')
    
    print(f"{config:<25} {runtime:<20} {steps_s:<20} {c6:<15} {c1e:<15} {gpu}")

print()
PYEOF

echo "" | tee -a "$SUMMARY"
echo "Full results: $RESULTS_BASE" | tee -a "$SUMMARY"
cat "$SUMMARY"
