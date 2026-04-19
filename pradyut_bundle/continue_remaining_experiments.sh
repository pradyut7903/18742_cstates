#!/usr/bin/env bash
set -uo pipefail

BUNDLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export RUN_ALL_EXPERIMENTS_NO_MAIN=1
# shellcheck disable=SC1091
source "$BUNDLE_DIR/run_all_experiments.sh"

main_continue() {
  log "Continuing remaining experiment phases from existing results tree"
  mkdir -p "$PRADYUT/experiments"
  : >>"$FAIL_LOG"
  kill_orphan_trace
  sync_workload_scripts

  sudo systemctl stop memcached 2>/dev/null || true
  sudo systemctl stop redis-server 2>/dev/null || true
  sudo pkill -9 -x memcached 2>/dev/null || true
  sudo pkill -9 -f '/usr/bin/redis-server' 2>/dev/null || true

  rm -rf "$RESULTS/e_memcached" "$RESULTS/e_redis" "$RESULTS/e_whisper" \
         "$RESULTS/e_yolo" "$RESULTS/e_augment" "$RESULTS/e_dlrm_stress" 2>/dev/null || true

  phase_w1_memcached
  phase_w2_redis
  phase_w3_whisper
  phase_w4_yolo
  phase_w5_augment
  phase_w6_stress_dlrm

  phase_analysis
  final_reset
  kill_orphan_trace
  log "Continuation complete. Failures (if any): $FAIL_LOG"
  if [[ -f "$FAIL_LOG" ]] && [[ -s "$FAIL_LOG" ]]; then
    log "Review failure log:"
    tail -20 "$FAIL_LOG" || true
  fi
  df -h / || true
}

main_continue "$@"
