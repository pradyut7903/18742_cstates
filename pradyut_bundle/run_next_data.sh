#!/usr/bin/env bash
set -uo pipefail

BUNDLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export RUN_ALL_EXPERIMENTS_NO_MAIN=1
# shellcheck disable=SC1091
source "$BUNDLE_DIR/run_all_experiments.sh"

NEXT_ROOT="$RESULTS/e_next"
NEXT_FAIL_LOG="$PRADYUT/experiments/next_data_failures.log"
TURBOSTAT_SHOW_COLUMNS="Package,Core,CPU,Busy%,Bzy_MHz,PkgWatt,Pkg%pc2,Pkg%pc3,Pkg%pc6,Pkg%pc7"
TURBOSTAT_FALLBACK_COLUMNS="Package,Core,CPU,Busy%,Bzy_MHz,PkgWatt"
TURBOSTAT_ACTIVE_COLUMNS="$TURBOSTAT_FALLBACK_COLUMNS"
CPUIDLE_SET_PATH=""
CPUIDLE_QUERY_PATH=""
CPUIDLE_AVAILABLE=""

log_next() {
  log "[e_next] $*"
}

record_failure() {
  echo "$(date -Is) $1" >>"$NEXT_FAIL_LOG"
}

ensure_next_root() {
  mkdir -p "$NEXT_ROOT" "$NEXT_ROOT/analysis" "$NEXT_ROOT/pkgc6_redo" "$NEXT_ROOT/memcached_sweep" \
    "$NEXT_ROOT/redis_sweep" "$NEXT_ROOT/teo_vs_menu" "$NEXT_ROOT/memcached_irq" "$NEXT_ROOT/dlrm_stress_sweep"
  : >>"$NEXT_FAIL_LOG"
}

stop_memcached_managed() {
  sudo systemctl stop memcached 2>/dev/null || true
  sudo pkill -9 -x memcached 2>/dev/null || true
  killall memcached 2>/dev/null || true
}

start_memcached_managed() {
  stop_memcached_managed
  taskset -c 0-3 memcached -t 4 -m 1024 -p 11211 -u "$(whoami)" -d
  sleep 2
}

stop_redis_managed() {
  sudo systemctl stop redis-server 2>/dev/null || true
  sudo pkill -9 -f '/usr/bin/redis-server' 2>/dev/null || true
  redis-cli shutdown 2>/dev/null || true
}

start_redis_managed() {
  stop_redis_managed
  taskset -c 0 redis-server --port 6379 --daemonize yes --save "" --appendonly no
  sleep 2
}

detect_cpuidle_governor_paths() {
  if [[ -e /sys/devices/system/cpu/cpuidle/current_governor ]]; then
    CPUIDLE_SET_PATH="/sys/devices/system/cpu/cpuidle/current_governor"
    CPUIDLE_QUERY_PATH="$CPUIDLE_SET_PATH"
  elif [[ -e /sys/devices/system/cpu/cpu0/cpuidle/governor ]]; then
    CPUIDLE_SET_PATH="/sys/devices/system/cpu/cpu*/cpuidle/governor"
    CPUIDLE_QUERY_PATH="/sys/devices/system/cpu/cpu0/cpuidle/governor"
  else
    CPUIDLE_SET_PATH=""
    if [[ -r /sys/devices/system/cpu/cpuidle/current_governor_ro ]]; then
      CPUIDLE_QUERY_PATH="/sys/devices/system/cpu/cpuidle/current_governor_ro"
    elif [[ -r /sys/devices/system/cpu/cpu0/cpuidle/governor_ro ]]; then
      CPUIDLE_QUERY_PATH="/sys/devices/system/cpu/cpu0/cpuidle/governor_ro"
    else
      CPUIDLE_QUERY_PATH=""
    fi
  fi
}

available_cpuidle_governors() {
  if [[ -r /sys/devices/system/cpu/cpuidle/available_governors ]]; then
    cat /sys/devices/system/cpu/cpuidle/available_governors
    return 0
  fi
  if [[ -r /sys/devices/system/cpu/cpu0/cpuidle/available_governors ]]; then
    cat /sys/devices/system/cpu/cpu0/cpuidle/available_governors
    return 0
  fi
  if [[ -r /sys/devices/system/cpu/cpu0/cpuidle/governor_ro ]]; then
    cat /sys/devices/system/cpu/cpu0/cpuidle/governor_ro
    return 0
  fi
  return 1
}

set_cpuidle_governor() {
  local governor="$1"
  if [[ -z "$CPUIDLE_SET_PATH" ]]; then
    return 1
  fi
  if [[ "$CPUIDLE_SET_PATH" == *"*"* ]]; then
    for path in /sys/devices/system/cpu/cpu*/cpuidle/governor; do
      echo "$governor" | sudo tee "$path" >/dev/null 2>&1 || true
    done
  else
    echo "$governor" | sudo tee "$CPUIDLE_SET_PATH" >/dev/null 2>&1
  fi
}

capture_repro_snapshot() {
  uname -a >"$NEXT_ROOT/uname.txt"
  cat /proc/cmdline >"$NEXT_ROOT/cmdline.txt"
  sysctl kernel.sched_* 2>/dev/null | head -50 >"$NEXT_ROOT/sysctl_sched_sample.txt" || true
  {
    echo "### /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"
    cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || true
    echo
    if [[ -n "$CPUIDLE_QUERY_PATH" ]]; then
      echo "### $CPUIDLE_QUERY_PATH"
      cat "$CPUIDLE_QUERY_PATH" 2>/dev/null || true
    fi
  } >"$NEXT_ROOT/governors.txt"
}

run_analysis_bundle() {
  log_next "Running analysis bundle"
  python3 "$WORKLOAD/next_data_analysis.py" --results-root "$RESULTS" --next-root "$NEXT_ROOT" \
    || record_failure "analysis_bundle_failed"
}

probe_turbostat_columns() {
  local probe="$NEXT_ROOT/turbostat_probe.txt"
  log_next "Probing turbostat columns"
  {
    echo "# $(date -Is)"
    echo "# sudo turbostat -h"
    sudo turbostat -h 2>&1 || true
    echo
    echo "# attempted columns: $TURBOSTAT_SHOW_COLUMNS"
    sudo turbostat --show "$TURBOSTAT_SHOW_COLUMNS" --interval 1 --num_iterations 3 2>&1 || true
  } | tee "$probe"
  if awk '/^Package[[:space:]]+Core[[:space:]]+CPU/ {print; exit}' "$probe" | grep -q "Pkg%pc6"; then
    TURBOSTAT_ACTIVE_COLUMNS="$TURBOSTAT_SHOW_COLUMNS"
    log_next "Pkg%pc6 columns available"
  else
    TURBOSTAT_ACTIVE_COLUMNS="$TURBOSTAT_FALLBACK_COLUMNS"
    echo >>"$probe"
    echo "# Pkg%pc6 unavailable or not parseable; using fallback columns." >>"$probe"
    log_next "Pkg%pc6 unavailable; using fallback columns"
  fi
}

run_turbostat_profiled() {
  local label="$1"
  local out_dir="$2"
  local cmd="$3"
  mkdir -p "$out_dir"
  sudo turbostat --show "$TURBOSTAT_ACTIVE_COLUMNS" --interval 1 --num_iterations 180 >"$out_dir/turbostat.log" 2>&1 &
  local tp=$!
  run_profiled "$label" "$out_dir" "$cmd"
  kill_turbostat "$tp"
}

phase_a_analysis() {
  log_next "Tier A analysis"
  run_analysis_bundle
}

phase_b1_pkgc6_redo() {
  log_next "B1 pkgc6 redo"
  probe_turbostat_columns
  mkdir -p "$NEXT_ROOT/pkgc6_redo/dlrm_consolidated_2core" "$NEXT_ROOT/pkgc6_redo/rl_consolidated_4core"
  c6_on
  steer_interrupts_to "3"
  set_freq_governor "powersave"
  run_turbostat_profiled "b1_dlrm_consolidated_2core" "$NEXT_ROOT/pkgc6_redo/dlrm_consolidated_2core" \
    "taskset -c 0-1 $DLRM_PY $DLRM_SCRIPT --batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200 --output_dir $NEXT_ROOT/pkgc6_redo/dlrm_consolidated_2core/dlrm_output"
  steer_interrupts_to "f"
  run_turbostat_profiled "b1_rl_consolidated_4core" "$NEXT_ROOT/pkgc6_redo/rl_consolidated_4core" \
    "taskset -c 0-3 $RL_PY $RL_SCRIPT --steps 10 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir $NEXT_ROOT/pkgc6_redo/rl_consolidated_4core/rl_output"
  restore_interrupts
}

run_memcached_sweep_point() {
  local run_id="$1"
  local clients="$2"
  local threads="$3"
  local c6_mode="$4"
  local out_dir="$NEXT_ROOT/memcached_sweep/$run_id"
  local cmd="memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text --clients=$clients --threads=$threads --test-time=120 --data-size=256 --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 --ratio=1:1 --hide-histogram"
  if [[ "$c6_mode" == "off" ]]; then
    c6_off
  else
    c6_on
  fi
  run_profiled "$run_id" "$out_dir" "$cmd"
}

phase_b2_memcached_sweep() {
  log_next "B2 memcached sweep"
  start_memcached_managed
  memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text \
    --clients=10 --threads=4 --requests=25000 --data-size=256 \
    --key-pattern=P:P --key-minimum=1 --key-maximum=1000000 --ratio=1:0 --hide-histogram >/dev/null 2>&1 || true
  run_memcached_sweep_point "mc_sweep_c01" 10 4 on
  run_memcached_sweep_point "mc_sweep_c02" 25 4 on
  run_memcached_sweep_point "mc_sweep_c03" 50 8 on
  run_memcached_sweep_point "mc_sweep_c04" 100 8 on
  run_memcached_sweep_point "mc_sweep_c03_c6off" 50 8 off
  stop_memcached_managed
  c6_on
}

run_redis_sweep_point() {
  local run_id="$1"
  local clients="$2"
  local threads="$3"
  local c6_mode="$4"
  local out_dir="$NEXT_ROOT/redis_sweep/$run_id"
  local cmd="memtier_benchmark --server=localhost --port=6379 --protocol=redis --clients=$clients --threads=$threads --test-time=120 --data-size=256 --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 --ratio=1:1 --hide-histogram"
  if [[ "$c6_mode" == "off" ]]; then
    c6_off
  else
    c6_on
  fi
  run_profiled "$run_id" "$out_dir" "$cmd"
}

phase_b3_redis_sweep() {
  log_next "B3 redis sweep"
  start_redis_managed
  memtier_benchmark --server=localhost --port=6379 --protocol=redis \
    --clients=10 --threads=4 --requests=25000 --data-size=256 \
    --key-pattern=P:P --key-minimum=1 --key-maximum=1000000 --ratio=1:0 --hide-histogram >/dev/null 2>&1 || true
  run_redis_sweep_point "rd_sweep_c01" 10 4 on
  run_redis_sweep_point "rd_sweep_c02" 25 4 on
  run_redis_sweep_point "rd_sweep_c03" 50 8 on
  run_redis_sweep_point "rd_sweep_c04" 100 8 on
  run_redis_sweep_point "rd_sweep_c03_c6off" 50 8 off
  stop_redis_managed
  c6_on
}

run_governor_ab_case() {
  local workload="$1"
  local governor="$2"
  local out_dir="$NEXT_ROOT/teo_vs_menu/$workload/$governor"
  if [[ "$workload" == "redis" ]]; then
    run_profiled "teo_vs_menu_${workload}_${governor}" "$out_dir" \
      "memtier_benchmark --server=localhost --port=6379 --protocol=redis --clients=50 --threads=8 --test-time=120 --data-size=256 --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 --ratio=1:1 --hide-histogram"
  else
    run_profiled "teo_vs_menu_${workload}_${governor}" "$out_dir" \
      "memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text --clients=50 --threads=8 --test-time=120 --data-size=256 --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 --ratio=1:1 --hide-histogram"
  fi
}

phase_b4_cpuidle_governor_ab() {
  log_next "B4 cpuidle governor A/B"
  detect_cpuidle_governor_paths
  CPUIDLE_AVAILABLE="$(available_cpuidle_governors 2>/dev/null || true)"
  {
    echo "# $(date -Is)"
    echo "current_driver:"
    cat /sys/devices/system/cpu/cpuidle/current_driver 2>/dev/null || true
    echo
    echo "available_governors:"
    echo "${CPUIDLE_AVAILABLE:-<none>}"
    echo
    echo "governor_path: ${CPUIDLE_SET_PATH:-<none>}"
  } >"$NEXT_ROOT/teo_vs_menu/governor_probe.txt"
  if [[ "$CPUIDLE_AVAILABLE" != *"teo"* ]]; then
    {
      echo
      echo "CONFIG_CPU_IDLE_GOV_TEO:"
      grep CONFIG_CPU_IDLE_GOV_TEO "/boot/config-$(uname -r)" 2>/dev/null || true
      echo
      echo "teo unavailable; skipped B4."
    } >>"$NEXT_ROOT/teo_vs_menu/governor_probe.txt"
    return 0
  fi

  c6_on
  start_redis_managed
  set_cpuidle_governor menu || record_failure "failed_to_set_menu_governor"
  run_governor_ab_case redis menu
  set_cpuidle_governor teo || record_failure "failed_to_set_teo_governor"
  run_governor_ab_case redis teo
  stop_redis_managed

  start_memcached_managed
  set_cpuidle_governor menu || record_failure "failed_to_reset_menu_governor"
  run_governor_ab_case memcached menu
  set_cpuidle_governor teo || record_failure "failed_to_reapply_teo_governor"
  run_governor_ab_case memcached teo
  stop_memcached_managed

  set_cpuidle_governor menu || true
}

phase_b5_irq_memcached() {
  log_next "B5 IRQ steering experiment"
  start_memcached_managed
  c6_on
  restore_interrupts
  run_profiled "memcached_irq_control" "$NEXT_ROOT/memcached_irq/control" \
    "taskset -c 2-5 memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text --clients=50 --threads=8 --test-time=120 --data-size=256 --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 --ratio=1:1 --hide-histogram"
  steer_interrupts_to "3"
  run_profiled "memcached_irq_steered" "$NEXT_ROOT/memcached_irq/steered" \
    "taskset -c 2-5 memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text --clients=50 --threads=8 --test-time=120 --data-size=256 --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 --ratio=1:1 --hide-histogram"
  restore_interrupts
  stop_memcached_managed
}

phase_b6_dlrm_stress_sweep() {
  log_next "B6 DLRM stress sweep"
  local stress_n
  for stress_n in 0 2 4 6 8; do
    local out_dir="$NEXT_ROOT/dlrm_stress_sweep/stress_cpu_${stress_n}"
    local sp=""
    c6_on
    if [[ "$stress_n" -gt 0 ]]; then
      taskset -c 20-39 stress-ng --cpu "$stress_n" --timeout 300 >/dev/null 2>&1 &
      sp=$!
      sleep 2
    fi
    run_profiled "dlrm_stress_cpu_${stress_n}" "$out_dir" \
      "taskset -c 0-19 $DLRM_PY $DLRM_SCRIPT --batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200 --output_dir $out_dir/dlrm_output"
    if [[ -n "$sp" ]]; then
      kill "$sp" 2>/dev/null || true
      wait "$sp" 2>/dev/null || true
    fi
  done
}

phase_c_packaging() {
  log_next "Tier C packaging"
  echo "B7 nohz_full skipped on $(date -Is): no reboot requested." >"$NEXT_ROOT/nohz_skipped.txt"
  capture_repro_snapshot
  run_analysis_bundle
}

main_next() {
  log_next "Starting EXPERIMENT_NEXT_DATA batch"
  ensure_next_root
  kill_orphan_trace
  sync_workload_scripts
  phase_a_analysis
  phase_b1_pkgc6_redo
  phase_b2_memcached_sweep
  phase_b3_redis_sweep
  phase_b4_cpuidle_governor_ab
  phase_b5_irq_memcached
  phase_b6_dlrm_stress_sweep
  phase_c_packaging
  final_reset
  kill_orphan_trace
  stop_memcached_managed
  stop_redis_managed
  log_next "EXP_NEXT complete. Failure log: $NEXT_FAIL_LOG"
  if [[ -s "$NEXT_FAIL_LOG" ]]; then
    tail -20 "$NEXT_FAIL_LOG" || true
  fi
}

if [[ "${RUN_NEXT_DATA_NO_MAIN:-0}" != "1" ]]; then
  main_next "$@"
fi
