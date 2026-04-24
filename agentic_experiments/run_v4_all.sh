#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON="$HOME/agentic_venv/bin/python3"
ORCH="$SCRIPT_DIR/profiling/profiling_orchestrator.py"
TRACES="$SCRIPT_DIR/traces_v4"
RESULTS="$SCRIPT_DIR/analysis/results_v4"
VLLM_LOG="$SCRIPT_DIR/vllm_server_8000.log"
MODEL_TINY="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
MODEL_TP4="meta-llama/Meta-Llama-3.1-8B-Instruct"
PORT=8000

GPU_COUNT="$(nvidia-smi -L | wc -l)"
DEFAULT_PL="$(nvidia-smi --query-gpu=power.default_limit --format=csv,noheader,nounits | awk 'NR==1 {v=int($1)} END {print v}')"

ensure_venv() {
  if [[ ! -x "$PYTHON" ]]; then
    bash "$SCRIPT_DIR/setup_env.sh"
  fi
  "$HOME/agentic_venv/bin/pip" install -q matplotlib pandas seaborn || true
}

stop_vllm() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -ti:${PORT} | xargs -r kill -9 || true
  else
    fuser -k ${PORT}/tcp 2>/dev/null || true
  fi
  sleep 2
}

wait_health() {
  for i in $(seq 1 120); do
    if curl -sf "http://localhost:${PORT}/health" >/dev/null 2>&1; then
      echo "[v4] vLLM healthy after ${i}s"
      return 0
    fi
    sleep 2
  done
  return 1
}

start_vllm_tiny() {
  stop_vllm
  : >"$VLLM_LOG"
  nohup "$HOME/agentic_venv/bin/python3" -m vllm.entrypoints.openai.api_server \
    --model "$MODEL_TINY" \
    --port "$PORT" \
    --tensor-parallel-size 1 \
    --gpu-memory-utilization 0.75 \
    --max-model-len 2048 \
    --enforce-eager \
    --enable-prefix-caching \
    --no-enable-log-requests \
    >"$VLLM_LOG" 2>&1 &
  wait_health || { echo "[v4] ERROR: Tiny vLLM failed to start"; tail -n 80 "$VLLM_LOG"; exit 1; }
}

start_vllm_tp4() {
  stop_vllm
  : >"$VLLM_LOG"
  nohup "$HOME/agentic_venv/bin/python3" -m vllm.entrypoints.openai.api_server \
    --model "$MODEL_TP4" \
    --port "$PORT" \
    --tensor-parallel-size 4 \
    --gpu-memory-utilization 0.9 \
    --max-model-len 2048 \
    --enforce-eager \
    --enable-prefix-caching \
    --no-enable-log-requests \
    >"$VLLM_LOG" 2>&1 &
  wait_health || return 1
}

reset_gpu_policy() {
  for g in $(seq 0 $((GPU_COUNT-1))); do
    sudo nvidia-smi -i "$g" -rgc || true
    sudo nvidia-smi -i "$g" -pl "$DEFAULT_PL" || true
  done
}

set_all_lgc() {
  local clk="$1"
  for g in $(seq 0 $((GPU_COUNT-1))); do
    sudo nvidia-smi -i "$g" -lgc "${clk},${clk}"
  done
}

set_all_powercap() {
  local pl="$1"
  for g in $(seq 0 $((GPU_COUNT-1))); do
    sudo nvidia-smi -i "$g" -pl "$pl"
  done
}

run_workload() {
  local wl="$1"; shift
  local c="$1"; shift
  local out="$1"; shift
  local model="$1"; shift
  local wl_script=""
  local extra_args=""
  local tasks=$((c*5))
  case "$wl" in
    A1) wl_script="workloads/react_hotpotqa.py"; extra_args="--num_tasks ${tasks} --max_steps 6 --concurrency ${c}" ;;
    A2) wl_script="workloads/rag_pipeline.py"; extra_args="--num_queries ${tasks} --corpus_size 50000 --concurrency ${c}" ;;
    A3) wl_script="workloads/langchain_qa.py"; extra_args="--num_queries ${tasks} --concurrency ${c}" ;;
    A4) wl_script="workloads/swe_agent_runner.py"; extra_args="--num_tasks ${tasks} --max_steps 5 --concurrency ${c}" ;;
    A5) wl_script="workloads/reflexion_math.py"; extra_args="--num_tasks ${tasks} --max_trials 3 --concurrency ${c}" ;;
    *) echo "Unknown workload ${wl}" >&2; exit 1 ;;
  esac
  sudo "$PYTHON" "$ORCH" \
    --cmd "$PYTHON $SCRIPT_DIR/${wl_script} --vllm_url http://localhost:${PORT} --model '$model' ${extra_args} --output ${out}/workload_traces" \
    --output "$out" \
    --workload_tag "$wl" \
    --cstate_config c6on \
    --interval_ms 50
}

phase1_floor() {
  echo "[v4] Phase 1: floor characterization"
  mkdir -p "$TRACES/floor"
  stop_vllm
  sudo nvidia-smi -pm 1

  mapfile -t ALL_CLOCKS < <(nvidia-smi -q -d SUPPORTED_CLOCKS -i 0 | awk '/Graphics/ {print $(NF-1)}' | awk '/^[0-9]+$/' | sort -n | uniq)
  if [[ "${#ALL_CLOCKS[@]}" -eq 0 ]]; then
    ALL_CLOCKS=(135 405 540 810 1005 1245 1380)
  fi
  # pick ~7 evenly spaced clocks
  mapfile -t CLOCKS < <(ALL="${ALL_CLOCKS[*]}" "$PYTHON" - <<'PY'
import os
vals=[int(x) for x in os.environ.get("ALL","").split() if x.strip()]
if len(vals)<=7:
    print("\n".join(str(v) for v in vals))
else:
    idx=[0, max(1,len(vals)//6), max(2,len(vals)//3), len(vals)//2, min(len(vals)-1, (2*len(vals))//3), min(len(vals)-1, (5*len(vals))//6), len(vals)-1]
    out=[]
    seen=set()
    for i in idx:
        v=vals[i]
        if v not in seen:
            out.append(v); seen.add(v)
    print("\n".join(str(v) for v in out))
PY
)
  if [[ "${#CLOCKS[@]}" -eq 0 ]]; then
    CLOCKS=("${ALL_CLOCKS[@]}")
  fi
  printf "%s\n" "${CLOCKS[@]}" > "$TRACES/floor/clock_levels_used.txt"
  for g in $(seq 0 $((GPU_COUNT-1))); do
    nvidia-smi -q -d SUPPORTED_CLOCKS -i "$g" > "$TRACES/floor/supported_clocks_gpu${g}.txt"
    for clk in "${CLOCKS[@]}"; do
      echo "[v4][phase1] gpu${g} clk=${clk}"
      sudo nvidia-smi -i "$g" -lgc "${clk},${clk}"
      sleep 5
      "$PYTHON" profiling/gpu_sampler.py --output "$TRACES/floor/gpu${g}_clk${clk}.csv" --interval_ms 50 &
      local spid=$!
      sleep 60
      kill "$spid" || true
      wait "$spid" 2>/dev/null || true
    done
    sudo nvidia-smi -i "$g" -rgc
  done
  reset_gpu_policy
}

phase2_ramp() {
  echo "[v4] Phase 2: rampup characterization"
  mkdir -p "$TRACES/rampup"
  start_vllm_tiny

  local min_clk max_clk
  min_clk="$(head -n1 "$TRACES/floor/clock_levels_used.txt")"
  max_clk="$(tail -n1 "$TRACES/floor/clock_levels_used.txt")"
  echo "mode,max_tokens,trial,ttft_ms,total_ms,clock_ramp_ms" > "$TRACES/rampup/rampup_requests.csv"

  local payload_base='{"model":"'"$MODEL_TINY"'","messages":[{"role":"user","content":"hello"}],"max_tokens":%TOK%}'
  local modes=(autoboost lock_low lock_high)
  local toks=(16 64 256 1024)
  for mode in "${modes[@]}"; do
    for tok in "${toks[@]}"; do
      for t in 1 2 3 4 5; do
        echo "[v4][phase2] mode=${mode} tok=${tok} t=${t}"
        set_all_lgc "$min_clk"
        curl -s http://localhost:${PORT}/v1/chat/completions -H "Content-Type: application/json" \
          -d "${payload_base/\%TOK\%/16}" >/dev/null || true

        local sfile="$TRACES/rampup/${mode}_tok${tok}_t${t}.csv"
        "$PYTHON" profiling/gpu_sampler.py --output "$sfile" --fast &
        local spid=$!
        sleep 0.3

        case "$mode" in
          autoboost) reset_gpu_policy ;;
          lock_low) set_all_lgc "$min_clk" ;;
          lock_high) set_all_lgc "$max_clk" ;;
        esac

        local times
        times="$(curl -s -o /dev/null -w "%{time_starttransfer},%{time_total}" \
          http://localhost:${PORT}/v1/chat/completions -H "Content-Type: application/json" \
          -d "${payload_base/\%TOK\%/${tok}}")"
        local ttft_ms total_ms
        ttft_ms="$(echo "$times" | awk -F, '{printf "%.4f", $1*1000}')"
        total_ms="$(echo "$times" | awk -F, '{printf "%.4f", $2*1000}')"
        kill "$spid" || true
        wait "$spid" 2>/dev/null || true

        local ramp_ms
        ramp_ms="$("$PYTHON" - <<PY
import csv
mx=float("${max_clk}")
th=0.9*mx
ts=[]
with open("${sfile}", newline="") as f:
    for r in csv.DictReader(f):
        try:
            if int(float(r.get("gpu_idx",0)))!=0: 
                continue
            ts.append((float(r.get("elapsed_s",0)), float(r.get("sm_clock_MHz",0))))
        except Exception:
            pass
if not ts:
    print("0.0")
else:
    t0=ts[0][0]
    hit=[t for t,c in ts if c>=th]
    if hit:
        print(f"{(hit[0]-t0)*1000.0:.4f}")
    else:
        print("0.0")
PY
)"
        echo "${mode},${tok},${t},${ttft_ms},${total_ms},${ramp_ms}" >> "$TRACES/rampup/rampup_requests.csv"
      done
    done
  done
  reset_gpu_policy
}

phase3_sweep() {
  echo "[v4] Phase 3: full sweep"
  mkdir -p "$TRACES/sweep"
  start_vllm_tiny
  local workloads=(A1 A2 A3 A4 A5)
  local concs=(1 2 4 8 16)
  for wl in "${workloads[@]}"; do
    for c in "${concs[@]}"; do
      for t in 1 2 3; do
        local tag="${wl}_c${c}_t${t}"
        echo "[v4][phase3] ${tag}"
        run_workload "$wl" "$c" "$TRACES/sweep/${tag}" "$MODEL_TINY"
        sleep 20
      done
    done
  done
}

phase4_clock_lock() {
  echo "[v4] Phase 4: clock lock A/B"
  mkdir -p "$TRACES/clock_lock"
  start_vllm_tiny
  "$PYTHON" analysis/gap_analyzer.py --traces_root "$TRACES" --output_dir "$RESULTS"
  local top_file="$RESULTS/phase4_top2_candidates.csv"
  if [[ ! -f "$top_file" ]]; then
    echo "[v4] ERROR: missing $top_file"
    exit 1
  fi
  mapfile -t combos < <(tail -n +2 "$top_file" | head -n 2 | awk -F, '{print $1","$2}')
  local min_clk max_clk
  min_clk="$(head -n1 "$TRACES/floor/clock_levels_used.txt")"
  max_clk="$(tail -n1 "$TRACES/floor/clock_levels_used.txt")"
  local modes=(default lock_low lock_high power_cap_low power_cap_mid)
  for combo in "${combos[@]}"; do
    local wl c
    wl="$(echo "$combo" | awk -F, '{print $1}')"
    c="$(echo "$combo" | awk -F, '{print $2}')"
    [[ -z "$wl" || -z "$c" ]] && continue
    for mode in "${modes[@]}"; do
      for t in 1 2 3; do
        reset_gpu_policy
        case "$mode" in
          default) reset_gpu_policy ;;
          lock_low) set_all_lgc "$min_clk" ;;
          lock_high) set_all_lgc "$max_clk" ;;
          power_cap_low) set_all_powercap 100 ;;
          power_cap_mid) set_all_powercap 150 ;;
        esac
        local tag="${wl}_c${c}_${mode}_t${t}"
        echo "[v4][phase4] ${tag}"
        run_workload "$wl" "$c" "$TRACES/clock_lock/${tag}" "$MODEL_TINY"
        sleep 20
      done
    done
  done
  reset_gpu_policy
}

phase5_tp4() {
  echo "[v4] Phase 5: tp=4 validation (Llama-3.1-8B)"
  mkdir -p "$TRACES/tp4"
  if ! start_vllm_tp4; then
    echo "[v4] WARN: failed to start ${MODEL_TP4} on tp=4. Skipping phase5."
    tail -n 120 "$VLLM_LOG" > "$TRACES/tp4/phase5_start_failure.log" || true
    return 0
  fi
  local workloads=(A1 A2 A4)
  local concs=(4 16)
  for wl in "${workloads[@]}"; do
    for c in "${concs[@]}"; do
      for t in 1 2 3; do
        local tag="${wl}_c${c}_t${t}"
        echo "[v4][phase5] ${tag}"
        run_workload "$wl" "$c" "$TRACES/tp4/${tag}" "$MODEL_TP4"
        sleep 20
      done
    done
  done
  reset_gpu_policy
}

phase6_analyze() {
  echo "[v4] Phase 6: analysis + deliverables"
  mkdir -p "$RESULTS"
  "$PYTHON" analysis/gap_analyzer.py --traces_root "$TRACES" --output_dir "$RESULTS"
  "$PYTHON" analysis/v4_postprocess.py --traces_root "$TRACES" --output_dir "$RESULTS"
}

main() {
  ensure_venv
  mkdir -p "$TRACES" "$RESULTS"
  rm -rf "$TRACES/floor" "$TRACES/rampup" "$TRACES/sweep" "$TRACES/clock_lock" "$TRACES/tp4"
  mkdir -p "$TRACES/floor" "$TRACES/rampup" "$TRACES/sweep" "$TRACES/clock_lock" "$TRACES/tp4"
  phase1_floor
  phase2_ramp
  phase3_sweep
  phase4_clock_lock
  phase5_tp4
  phase6_analyze
  echo "[v4] COMPLETE"
}

main "$@"
