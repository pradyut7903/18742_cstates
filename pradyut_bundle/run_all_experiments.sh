#!/usr/bin/env bash
# Full experiment suite from EXPERIMENT_INSTRUCTIONS.md (execution order table).
# Deploy: copy this folder to the CloudLab node, then:
#   cd /users/sorendu/pradyut && bash pradyut_bundle/run_all_experiments.sh
# Requires: passwordless sudo, network for apt/pip, ~4–5+ hours, sufficient disk.

# nounset + pipefail; no -e so one failed profile does not abort the whole suite
set -uo pipefail

BUNDLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PRADYUT="${PRADYUT:-/users/sorendu/pradyut}"
TOOLKIT="$PRADYUT/profiling_toolkit"
WORKLOAD="$PRADYUT/workload"
RESULTS="$PRADYUT/experiments/results"
FAIL_LOG="$PRADYUT/experiments/experiment_failures.log"
VLLM_VENV="$PRADYUT/vllm_venv"
GAN_VENV="${GAN_VENV:-/proj/cpu-utilization-PG0/gan_venv}"
RL_VENV="$PRADYUT/rl_venv"
# Prefer rl_venv; on nodes without it, use gan_venv (torch+cuda) for rl_train.py
if [[ -x "$RL_VENV/bin/python3" ]]; then
  RL_PY="$RL_VENV/bin/python3"
elif [[ -x "$GAN_VENV/bin/python3" ]]; then
  RL_PY="$GAN_VENV/bin/python3"
else
  RL_PY="$VLLM_VENV/bin/python3"
fi

export PATH=/usr/local/cuda-12.4/bin:${PATH:-}
export LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:${LD_LIBRARY_PATH:-}
export YOLO_CONFIG_DIR="${YOLO_CONFIG_DIR:-/tmp/Ultralytics}"

DLRM_PY="$GAN_VENV/bin/python3"
DLRM_SCRIPT="$WORKLOAD/dlrm_inference.py"
DLRM_ARGS="--batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200"

RL_SCRIPT="$WORKLOAD/rl_train.py"

mkdir -p "$WORKLOAD" "$RESULTS"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

# Orphan trace-cmd processes (see EXPERIMENT_INSTRUCTIONS gotchas) break the next run.
kill_orphan_trace() {
  if pgrep -f 'trace-cmd record' >/dev/null 2>&1; then
    log "Cleaning orphan trace-cmd processes..."
    sudo pkill -INT -f 'trace-cmd record' 2>/dev/null || true
    sleep 3
    sudo pkill -9 -f 'trace-cmd record' 2>/dev/null || true
    sleep 1
  fi
}

# Kill turbostat properly: sudo ignores SIGTERM, so we SIGKILL both sudo and its child.
kill_turbostat() {
  local tp="${1:-}"
  if [[ -n "$tp" ]]; then
    # Kill turbostat children first (they run as root under sudo)
    local children
    children=$(ps --ppid "$tp" -o pid --no-headers 2>/dev/null || true)
    for cpid in $children; do
      sudo kill -9 "$cpid" 2>/dev/null || true
    done
    # Now kill the sudo wrapper itself
    sudo kill -9 "$tp" 2>/dev/null || true
    kill -9 "$tp" 2>/dev/null || true
    wait "$tp" 2>/dev/null || true
  fi
  # Belt-and-suspenders: kill any orphaned turbostat
  sudo pkill -9 -f '/turbostat ' 2>/dev/null || true
}

# Fresh results: archive previous tree so this run is self-contained.
fresh_results_dir() {
  if [[ -d "$RESULTS" ]] && [[ -n "$(ls -A "$RESULTS" 2>/dev/null)" ]]; then
    local ts
    ts=$(date +%Y%m%d_%H%M%S)
    local arch="${RESULTS}_archive_${ts}"
    log "Archiving previous results: $RESULTS -> $arch"
    mv "$RESULTS" "$arch" || { log "WARN: could not archive results"; return 0; }
  fi
  mkdir -p "$RESULTS"
  echo "Run started $(date -Is)" >"$RESULTS/RUN_INFO.txt"
  echo "Host: $(hostname)" >>"$RESULTS/RUN_INFO.txt"
}

sync_workload_scripts() {
  log "Copying workload Python files from bundle -> $WORKLOAD"
  cp -f "$BUNDLE_DIR/workload/"*.py "$WORKLOAD/"
  chmod +x "$WORKLOAD/"*.py 2>/dev/null || true
}

cleanup_ftrace() {
  local d="$1"
  rm -f "$d/ftrace_trace.dat" "$d/ftrace_report.txt" 2>/dev/null || true
}

verify_profile_outputs() {
  local out_dir="$1"
  [[ -f "$out_dir/rapl_trace.csv" ]] || return 1
  [[ -f "$out_dir/run_metadata.json" ]] || return 1
  [[ -f "$out_dir/idle_events.csv" ]] || return 1
  [[ -s "$out_dir/rapl_trace.csv" ]] || return 1
  return 0
}

run_profiled() {
  local label="$1"
  local out_dir="$2"
  local cmd="$3"
  local attempt ort
  for attempt in 1 2; do
    kill_orphan_trace
    log "=== PROFILE: $label -> $out_dir (attempt $attempt) ==="
    rm -rf "${out_dir}.partial" 2>/dev/null || true
    mkdir -p "$out_dir"
    df -h / >>"$out_dir/disk_check.txt" 2>&1 || true
    set +o pipefail
    ort=0
    sudo python3 "$TOOLKIT/profile_orchestrator.py" \
      --cmd "$cmd" \
      --output "$out_dir" \
      --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
      --cpuidle_snapshot --msr_snapshot --trace_idle \
      2>&1 | tee "$out_dir/orchestrator.log" || ort=$?
    set -o pipefail
    cleanup_ftrace "$out_dir"
    df -h / >>"$out_dir/disk_check.txt" 2>&1 || true
    if verify_profile_outputs "$out_dir"; then
      [[ "$ort" -eq 0 ]] || log "NOTE: orchestrator exit $ort but outputs present for $label"
      return 0
    fi
    log "VERIFY FAIL for $label (attempt $attempt); see $out_dir/orchestrator.log"
    echo "$(date -Is) attempt=$attempt label=$label out=$out_dir orchestrator_exit=$ort" >>"$FAIL_LOG"
    [[ "$attempt" -eq 1 ]] && rm -rf "$out_dir" 2>/dev/null || true
  done
  mkdir -p "$out_dir"
  echo "FAILED after 2 attempts" >"$out_dir/VERIFY_FAILED"
  log "PERMANENT VERIFY FAIL: $label -> $out_dir"
  return 0
}

c6_off() {
  for i in $(seq 0 39); do
    echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable >/dev/null 2>&1 || true
  done
  sleep 1
}

c6_on() {
  for i in $(seq 0 39); do
    echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable >/dev/null 2>&1 || true
  done
  sleep 1
}

set_freq_governor() {
  local gov="$1"
  log "[freq] governor=$gov"
  for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
    echo "$gov" | sudo tee "$cpu" >/dev/null 2>&1 || true
  done
}

set_min_freq() {
  for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_max_freq; do
    echo "800000" | sudo tee "$cpu" >/dev/null 2>&1 || true
  done
  for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_min_freq; do
    echo "800000" | sudo tee "$cpu" >/dev/null 2>&1 || true
  done
}

reset_freq() {
  local min_hw max_hw
  min_hw=$(cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_min_freq)
  max_hw=$(cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq)
  for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_min_freq; do
    echo "$min_hw" | sudo tee "$cpu" >/dev/null 2>&1 || true
  done
  for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_max_freq; do
    echo "$max_hw" | sudo tee "$cpu" >/dev/null 2>&1 || true
  done
}

steer_interrupts_to() {
  local cpumask="$1"
  log "[irq] steer mask=$cpumask"
  sudo systemctl stop irqbalance 2>/dev/null || true
  sudo killall irqbalance 2>/dev/null || true
  for irq in $(ls /proc/irq/ 2>/dev/null | grep -E '^[0-9]+$'); do
    echo "$cpumask" | sudo tee /proc/irq/$irq/smp_affinity >/dev/null 2>&1 || true
  done
}

restore_interrupts() {
  log "[irq] restore irqbalance"
  sudo systemctl start irqbalance 2>/dev/null || true
}

final_reset() {
  log "Final reset: C6 on, powersave, irqbalance, freq range"
  restore_interrupts
  reset_freq
  set_freq_governor "powersave"
  c6_on
}

install_dependencies() {
  log "Installing system packages (apt)..."
  # apt occasionally segfaults on CloudLab images; do not abort the whole suite.
  sudo apt-get update || log "WARN: apt-get update failed (continuing)"
  sudo apt-get install -y \
    memcached redis-server redis-tools stress-ng trace-cmd ffmpeg msr-tools libtool \
    build-essential autoconf automake libpcre3-dev libevent-dev pkg-config \
    zlib1g-dev libssl-dev linux-tools-generic linux-tools-common \
    || log "WARN: apt-get install failed (continuing; ensure deps manually)"

  if ! command -v memtier_benchmark >/dev/null 2>&1; then
    log "Building memtier_benchmark..."
    rm -rf /tmp/memtier_benchmark
    git clone https://github.com/RedisLabs/memtier_benchmark.git /tmp/memtier_benchmark
    ( cd /tmp/memtier_benchmark && autoreconf -ivf && ./configure && make -j"$(nproc)" && sudo make install )
  fi

  log "Python deps (vLLM venv): whisper, ultralytics, opencv..."
  # shellcheck disable=SC1090
  source "$VLLM_VENV/bin/activate"
  pip install --quiet openai-whisper soundfile ultralytics opencv-python-headless || true

  log "Ensure numpy for analysis scripts..."
  pip install --quiet numpy || true
}

prepare_whisper_audio() {
  if [ ! -s /tmp/test_audio.wav ]; then
    log "Generating synthetic /tmp/test_audio.wav (5 min)..."
    python3 - <<'PY'
import numpy as np, struct, wave
sr = 16000
dur = 300
samples = (np.random.randn(sr * dur) * 3000).astype(np.int16)
for i in range(0, len(samples), sr * 5):
    if (i // (sr*5)) % 3 == 0:
        samples[i:i+sr*3] = (samples[i:i+sr*3] * 0.01).astype(np.int16)
with wave.open('/tmp/test_audio.wav', 'w') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes(samples.tobytes())
print('ok')
PY
  fi
}

# --- Part 2: P-state x C-state (DLRM) ---
phase_pstate_dlrm() {
  log "PART 2 — DLRM P-state matrix (6 runs)"
  set_freq_governor "powersave"
  set_min_freq
  c6_off
  run_profiled "minfreq_c6off" "$RESULTS/e_pstate_dlrm/minfreq_c6off" \
    "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/minfreq_c6off/dlrm_output"

  c6_on
  run_profiled "minfreq_c6on" "$RESULTS/e_pstate_dlrm/minfreq_c6on" \
    "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/minfreq_c6on/dlrm_output"

  reset_freq
  set_freq_governor "powersave"
  c6_off
  run_profiled "default_c6off" "$RESULTS/e_pstate_dlrm/default_c6off" \
    "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/default_c6off/dlrm_output"

  c6_on
  run_profiled "default_c6on" "$RESULTS/e_pstate_dlrm/default_c6on" \
    "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/default_c6on/dlrm_output"

  set_freq_governor "performance"
  c6_off
  run_profiled "maxfreq_c6off" "$RESULTS/e_pstate_dlrm/maxfreq_c6off" \
    "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/maxfreq_c6off/dlrm_output"

  c6_on
  run_profiled "maxfreq_c6on" "$RESULTS/e_pstate_dlrm/maxfreq_c6on" \
    "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/maxfreq_c6on/dlrm_output"

  reset_freq
  set_freq_governor "powersave"
  c6_on
}

phase_pstate_rl() {
  log "PART 2 — RL P-state matrix (6 runs)"
  local base
  base="$RL_PY $RL_SCRIPT --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir"

  set_freq_governor "powersave"
  set_min_freq
  c6_off
  run_profiled "rl_minfreq_c6off" "$RESULTS/e_pstate_rl/minfreq_c6off" \
    "$base $RESULTS/e_pstate_rl/minfreq_c6off/rl_output"

  c6_on
  run_profiled "rl_minfreq_c6on" "$RESULTS/e_pstate_rl/minfreq_c6on" \
    "$base $RESULTS/e_pstate_rl/minfreq_c6on/rl_output"

  reset_freq
  set_freq_governor "powersave"
  c6_off
  run_profiled "rl_default_c6off" "$RESULTS/e_pstate_rl/default_c6off" \
    "$base $RESULTS/e_pstate_rl/default_c6off/rl_output"

  c6_on
  run_profiled "rl_default_c6on" "$RESULTS/e_pstate_rl/default_c6on" \
    "$base $RESULTS/e_pstate_rl/default_c6on/rl_output"

  set_freq_governor "performance"
  c6_off
  run_profiled "rl_maxfreq_c6off" "$RESULTS/e_pstate_rl/maxfreq_c6off" \
    "$base $RESULTS/e_pstate_rl/maxfreq_c6off/rl_output"

  c6_on
  run_profiled "rl_maxfreq_c6on" "$RESULTS/e_pstate_rl/maxfreq_c6on" \
    "$base $RESULTS/e_pstate_rl/maxfreq_c6on/rl_output"

  reset_freq
  set_freq_governor "powersave"
  c6_on
}

phase_pkg_baseline() {
  log "PART 3.1 — Package C-state baseline (DLRM + RL, turbostat)"
  mkdir -p "$RESULTS/e_pkgc6_baseline"
  sudo turbostat --show Core,CPU,Avg_MHz,Busy%,Bzy_MHz,PkgWatt,Pkg%pc2,Pkg%pc6,CoreTmp \
    --interval 2 --num_iterations 400 2>/dev/null >"$RESULTS/e_pkgc6_baseline/dlrm_c6on_turbostat.log" &
  local tp=$!
  c6_on
  run_profiled "pkg_baseline_dlrm" "$RESULTS/e_pkgc6_baseline/dlrm_default" \
    "$DLRM_PY $DLRM_SCRIPT --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_pkgc6_baseline/dlrm_default/dlrm_output --warmup 200"
  kill_turbostat $tp

  sudo turbostat --show Core,CPU,Avg_MHz,Busy%,Bzy_MHz,PkgWatt,Pkg%pc2,Pkg%pc6,CoreTmp \
    --interval 2 --num_iterations 400 2>/dev/null >"$RESULTS/e_pkgc6_baseline/rl_c6on_turbostat.log" &
  tp=$!
  run_profiled "pkg_baseline_rl" "$RESULTS/e_pkgc6_baseline/rl_default" \
    "$RL_PY $RL_SCRIPT --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir $RESULTS/e_pkgc6_baseline/rl_default/rl_output"
  kill_turbostat $tp
}

phase_pkg_consolidate_dlrm() {
  log "PART 3.2 — DLRM interrupt consolidation (4 configs)"
  mkdir -p "$RESULTS/e_pkgc6_consolidate"
  local DLRM_BASE
  DLRM_BASE="$DLRM_PY $DLRM_SCRIPT --batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200"
  c6_on

  restore_interrupts
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 200 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate/spread_turbostat.log" &
  local tp=$!
  run_profiled "spread" "$RESULTS/e_pkgc6_consolidate/spread" \
    "$DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/spread/dlrm_output"
  kill_turbostat $tp

  steer_interrupts_to "f"
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 200 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate/consolidated_4core_turbostat.log" &
  tp=$!
  run_profiled "consolidated_4core" "$RESULTS/e_pkgc6_consolidate/consolidated_4core" \
    "taskset -c 0-3 $DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/consolidated_4core/dlrm_output"
  kill_turbostat $tp

  steer_interrupts_to "3"
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 200 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate/consolidated_2core_turbostat.log" &
  tp=$!
  run_profiled "consolidated_2core" "$RESULTS/e_pkgc6_consolidate/consolidated_2core" \
    "taskset -c 0-1 $DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/consolidated_2core/dlrm_output"
  kill_turbostat $tp

  steer_interrupts_to "1"
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 200 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate/consolidated_1core_turbostat.log" &
  tp=$!
  run_profiled "consolidated_1core" "$RESULTS/e_pkgc6_consolidate/consolidated_1core" \
    "taskset -c 0 $DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/consolidated_1core/dlrm_output"
  kill_turbostat $tp

  restore_interrupts
}

phase_pkg_consolidate_rl() {
  log "PART 3.2 — RL interrupt consolidation (3 configs per instructions)"
  mkdir -p "$RESULTS/e_pkgc6_consolidate_rl"
  local RL_CMD_BASE
  RL_CMD_BASE="$RL_PY $RL_SCRIPT --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64"
  c6_on

  restore_interrupts
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 400 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate_rl/spread_turbostat.log" &
  local tp=$!
  run_profiled "rl_spread" "$RESULTS/e_pkgc6_consolidate_rl/spread" \
    "$RL_CMD_BASE --output_dir $RESULTS/e_pkgc6_consolidate_rl/spread/rl_output"
  kill_turbostat $tp

  steer_interrupts_to "f"
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 400 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate_rl/consolidated_4core_turbostat.log" &
  tp=$!
  run_profiled "rl_4core" "$RESULTS/e_pkgc6_consolidate_rl/consolidated_4core" \
    "taskset -c 0-3 $RL_CMD_BASE --output_dir $RESULTS/e_pkgc6_consolidate_rl/consolidated_4core/rl_output"
  kill_turbostat $tp

  steer_interrupts_to "3"
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 400 \
    2>/dev/null >"$RESULTS/e_pkgc6_consolidate_rl/consolidated_2core_turbostat.log" &
  tp=$!
  run_profiled "rl_2core" "$RESULTS/e_pkgc6_consolidate_rl/consolidated_2core" \
    "taskset -c 0-1 $RL_CMD_BASE --output_dir $RESULTS/e_pkgc6_consolidate_rl/consolidated_2core/rl_output"
  kill_turbostat $tp

  restore_interrupts
}

phase_combined_best() {
  log "PART 3.4 — Combined best (performance + C6 + taskset + IRQ steer)"
  mkdir -p "$RESULTS/e_combined_best"
  steer_interrupts_to "3"
  set_freq_governor "performance"
  c6_on
  sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 200 \
    2>/dev/null >"$RESULTS/e_combined_best/turbostat.log" &
  local tp=$!
  run_profiled "combined_best" "$RESULTS/e_combined_best" \
    "taskset -c 0-1 $DLRM_PY $DLRM_SCRIPT --batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200 --output_dir $RESULTS/e_combined_best/dlrm_output"
  kill_turbostat $tp
  restore_interrupts
  reset_freq
  set_freq_governor "powersave"
  c6_on
}

phase_w1_memcached() {
  log "W1 Memcached"
  sudo systemctl stop memcached 2>/dev/null || true
  sudo pkill -9 -x memcached 2>/dev/null || true
  killall memcached 2>/dev/null || true
  taskset -c 0-3 memcached -t 4 -m 1024 -p 11211 -u "$(whoami)" -d
  sleep 2
  memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text \
    --clients=10 --threads=4 --requests=25000 --data-size=256 \
    --key-pattern=P:P --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:0 --hide-histogram || true
  local MEMCACHED_CMD
  MEMCACHED_CMD="memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text \
    --clients=50 --threads=8 --test-time=120 --data-size=256 \
    --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:1 --hide-histogram"
  c6_off
  run_profiled "memcached_c6off" "$RESULTS/e_memcached/c6off" "$MEMCACHED_CMD"
  c6_on
  run_profiled "memcached_c6on" "$RESULTS/e_memcached/c6on" "$MEMCACHED_CMD"
  sudo pkill -9 -x memcached 2>/dev/null || true
  killall memcached 2>/dev/null || true
}

phase_w2_redis() {
  log "W2 Redis"
  sudo systemctl stop redis-server 2>/dev/null || true
  sudo pkill -9 -f '/usr/bin/redis-server' 2>/dev/null || true
  redis-cli shutdown 2>/dev/null || true
  taskset -c 0 redis-server --port 6379 --daemonize yes --save "" --appendonly no
  sleep 2
  memtier_benchmark --server=localhost --port=6379 --protocol=redis \
    --clients=10 --threads=4 --requests=25000 --data-size=256 \
    --key-pattern=P:P --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:0 --hide-histogram || true
  local REDIS_CMD
  REDIS_CMD="memtier_benchmark --server=localhost --port=6379 --protocol=redis \
    --clients=50 --threads=8 --test-time=120 --data-size=256 \
    --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:1 --hide-histogram"
  c6_off
  run_profiled "redis_c6off" "$RESULTS/e_redis/c6off" "$REDIS_CMD"
  c6_on
  run_profiled "redis_c6on" "$RESULTS/e_redis/c6on" "$REDIS_CMD"
  sudo pkill -9 -f '/usr/bin/redis-server' 2>/dev/null || true
  redis-cli shutdown 2>/dev/null || true
}

phase_w3_whisper() {
  log "W3 Whisper"
  prepare_whisper_audio
  local W_OFF W_ON
  W_OFF="$VLLM_VENV/bin/python3 $WORKLOAD/whisper_streaming.py --audio /tmp/test_audio.wav --model_size base --chunk_seconds 5.0 --output_dir $RESULTS/e_whisper/c6off/whisper_output"
  c6_off
  run_profiled "whisper_c6off" "$RESULTS/e_whisper/c6off" "$W_OFF"
  W_ON="$VLLM_VENV/bin/python3 $WORKLOAD/whisper_streaming.py --audio /tmp/test_audio.wav --model_size base --chunk_seconds 5.0 --output_dir $RESULTS/e_whisper/c6on/whisper_output"
  c6_on
  run_profiled "whisper_c6on" "$RESULTS/e_whisper/c6on" "$W_ON"
}

phase_w4_yolo() {
  log "W4 YOLO"
  local Y_OFF Y_ON
  Y_OFF="$VLLM_VENV/bin/python3 $WORKLOAD/yolo_inference.py --num_frames 3000 --output_dir $RESULTS/e_yolo/c6off/yolo_output"
  c6_off
  run_profiled "yolo_c6off" "$RESULTS/e_yolo/c6off" "$Y_OFF"
  Y_ON="$VLLM_VENV/bin/python3 $WORKLOAD/yolo_inference.py --num_frames 3000 --output_dir $RESULTS/e_yolo/c6on/yolo_output"
  c6_on
  run_profiled "yolo_c6on" "$RESULTS/e_yolo/c6on" "$Y_ON"
}

phase_w5_augment() {
  log "W5 Augment train"
  local AUG
  AUG="$GAN_VENV/bin/python3 $WORKLOAD/augment_train.py --epochs 3 --batch_size 128 --num_workers 8 --output_dir"
  c6_off
  run_profiled "augment_c6off" "$RESULTS/e_augment/c6off" \
    "$AUG $RESULTS/e_augment/c6off/aug_output"
  c6_on
  run_profiled "augment_c6on" "$RESULTS/e_augment/c6on" \
    "$AUG $RESULTS/e_augment/c6on/aug_output"
}

phase_w6_stress_dlrm() {
  log "W6 DLRM + stress-ng"
  c6_on
  run_profiled "dlrm_no_stress" "$RESULTS/e_dlrm_stress/no_stress" \
    "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_dlrm_stress/no_stress/dlrm_output --warmup 200"

  taskset -c 10-13 stress-ng --cpu 4 --timeout 300 &
  local sp=$!
  sleep 2
  run_profiled "dlrm_medium_stress" "$RESULTS/e_dlrm_stress/medium_stress" \
    "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_dlrm_stress/medium_stress/dlrm_output --warmup 200"
  kill $sp 2>/dev/null || true
  wait $sp 2>/dev/null || true

  taskset -c 10-19 stress-ng --cpu 10 --timeout 300 &
  sp=$!
  sleep 2
  run_profiled "dlrm_heavy_stress" "$RESULTS/e_dlrm_stress/heavy_stress" \
    "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_dlrm_stress/heavy_stress/dlrm_output --warmup 200"
  kill $sp 2>/dev/null || true
  wait $sp 2>/dev/null || true
}

phase_analysis() {
  log "PART 4 — Analysis scripts"
  python3 "$WORKLOAD/compute_edp.py" "$RESULTS/e_pstate_dlrm" || true
  python3 "$WORKLOAD/compute_edp.py" "$RESULTS/e_pstate_rl" || true
  python3 "$WORKLOAD/master_summary.py" "$RESULTS" || true
  mapfile -t _ts < <(find "$RESULTS/e_pkgc6_consolidate" -maxdepth 1 -name '*_turbostat.log' 2>/dev/null || true)
  if [ "${#_ts[@]}" -gt 0 ]; then
    python3 "$WORKLOAD/analyze_pkgc6.py" "${_ts[@]}" || true
  fi
  python3 "$WORKLOAD/core_idle_timeline.py" \
    "$RESULTS/e_pkgc6_consolidate/spread/idle_events.csv" \
    "$RESULTS/e_pkgc6_consolidate/consolidated_2core/idle_events.csv" 2>/dev/null || true
}

main() {
  log "Starting full experiment suite. df -h:"
  df -h / || true
  mkdir -p "$PRADYUT/experiments"
  : >>"$FAIL_LOG"
  kill_orphan_trace
  fresh_results_dir
  sync_workload_scripts

  if [ "${SKIP_INSTALL:-0}" != "1" ]; then
    install_dependencies
  else
    log "SKIP_INSTALL=1 — skipping apt/memtier/pip"
  fi

  phase_pstate_dlrm
  phase_pstate_rl
  phase_pkg_baseline
  phase_pkg_consolidate_dlrm
  phase_pkg_consolidate_rl
  phase_combined_best

  phase_w1_memcached
  phase_w2_redis
  phase_w3_whisper
  phase_w4_yolo
  phase_w5_augment
  phase_w6_stress_dlrm

  phase_analysis
  final_reset
  kill_orphan_trace
  log "All phases complete. Failures (if any): $FAIL_LOG"
  if [[ -f "$FAIL_LOG" ]] && [[ -s "$FAIL_LOG" ]]; then
    log "Review failure log:"; tail -20 "$FAIL_LOG" || true
  fi
  df -h / || true
}

if [[ "${RUN_ALL_EXPERIMENTS_NO_MAIN:-0}" != "1" ]]; then
  main "$@"
fi
