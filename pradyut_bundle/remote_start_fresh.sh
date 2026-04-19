#!/usr/bin/env bash
# Run on the CloudLab node: bash remote_start_fresh.sh
set -euo pipefail
pkill -f run_all_experiments 2>/dev/null || true
sudo pkill -9 -f 'trace-cmd record' 2>/dev/null || true
sleep 2
LOG=/users/sorendu/pradyut/experiments/master_experiment.log
echo "" >>"$LOG"
echo "======== FRESH RUN $(date -Is) ========" >>"$LOG"
chmod +x /users/sorendu/pradyut/pradyut_bundle/run_all_experiments.sh
nohup env SKIP_INSTALL=1 bash /users/sorendu/pradyut/pradyut_bundle/run_all_experiments.sh >>"$LOG" 2>&1 &
echo $! >/users/sorendu/pradyut/experiments/runner.pid
echo "Started PID $(cat /users/sorendu/pradyut/experiments/runner.pid)"
sleep 5
tail -35 "$LOG"
