#!/usr/bin/env bash
# =============================================================================
# run_experiments.sh — Main driver for agentic workload profiling experiments
#
# Runs all 5 workloads × 2 C-state configs × 3 trials.
# Must be run with sudo (for C-state control and ftrace).
#
# Usage:
#   cd ~/cstates_master/agentic_experiments
#   sudo bash run_experiments.sh [options]
#
# Options:
#   --vllm_url URL         vLLM server URL (default: http://localhost:8000)
#   --model MODEL          Model name (default: TinyLlama/TinyLlama-1.1B-Chat-v1.0)
#   --trials N             Number of trials per config (default: 3)
#   --workloads A1,A2,...  Comma-separated workload IDs (default: A1,A2,A3,A4,A5)
#   --skip_ftrace          Skip ftrace (if trace-cmd not installed)
#   --skip_perf            Skip perf stat
#   --dry_run              Print commands without running
#   --interval_ms MS       Sampler interval in ms (default: 250)
# =============================================================================
set -euo pipefail

# ---- Defaults ----
VLLM_URL="http://localhost:8000"
MODEL="TinyLlama/TinyLlama-1.1B-Chat-v1.0"
TRIALS=3
WORKLOADS="A1,A2,A3,A4,A5"
SKIP_FTRACE=""
SKIP_PERF=""
DRY_RUN=""
INTERVAL_MS=250

# ---- Parse args ----
while [[ $# -gt 0 ]]; do
    case $1 in
        --vllm_url)    VLLM_URL="$2";   shift 2;;
        --model)       MODEL="$2";       shift 2;;
        --trials)      TRIALS="$2";      shift 2;;
        --workloads)   WORKLOADS="$2";   shift 2;;
        --skip_ftrace) SKIP_FTRACE="--skip_ftrace"; shift;;
        --skip_perf)   SKIP_PERF="--skip_perf"; shift;;
        --dry_run)     DRY_RUN="1"; shift;;
        --interval_ms) INTERVAL_MS="$2"; shift 2;;
        *) echo "Unknown arg: $1"; exit 1;;
    esac
done

# ---- Paths ----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILING_DIR="$SCRIPT_DIR/profiling"
WORKLOAD_DIR="$SCRIPT_DIR/workloads"
TRACES_DIR="$SCRIPT_DIR/traces"
VENV="$HOME/agentic_venv"
PYTHON="$VENV/bin/python3"
ORCHESTRATOR="$PROFILING_DIR/profiling_orchestrator.py"

mkdir -p "$TRACES_DIR"

log() { echo "[$(date '+%H:%M:%S')] $*"; }

maybe_run() {
    if [ -n "$DRY_RUN" ]; then
        echo "DRY_RUN: $*"
    else
        eval "$*"
    fi
}

# ---- Workload commands ----
declare -A WORKLOAD_CMD
WORKLOAD_CMD["A1"]="$PYTHON $WORKLOAD_DIR/react_hotpotqa.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 20 --max_steps 6"
WORKLOAD_CMD["A2"]="$PYTHON $WORKLOAD_DIR/rag_pipeline.py --vllm_url $VLLM_URL --model '$MODEL' --num_queries 30 --corpus_size 100000"
WORKLOAD_CMD["A3"]="$PYTHON $WORKLOAD_DIR/langchain_qa.py --vllm_url $VLLM_URL --model '$MODEL' --num_queries 15"
WORKLOAD_CMD["A4"]="$PYTHON $WORKLOAD_DIR/swe_agent_runner.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 10 --max_steps 5"
WORKLOAD_CMD["A5"]="$PYTHON $WORKLOAD_DIR/reflexion_math.py --vllm_url $VLLM_URL --model '$MODEL' --num_tasks 15 --max_trials 3"

declare -A WORKLOAD_NAME
WORKLOAD_NAME["A1"]="ReAct_HotpotQA"
WORKLOAD_NAME["A2"]="RAG_Pipeline"
WORKLOAD_NAME["A3"]="LangChain_QA"
WORKLOAD_NAME["A4"]="SWEAgent_Coding"
WORKLOAD_NAME["A5"]="Reflexion_MATH"

# ---- C-state configs ----
CSTATE_CONFIGS=("c6off" "c6on")

check_vllm() {
    log "Checking vLLM server at $VLLM_URL..."
    if curl -sf "$VLLM_URL/health" > /dev/null 2>&1; then
        log "vLLM server is UP"
    else
        log "ERROR: vLLM server not responding at $VLLM_URL"
        log "Start it with: bash start_vllm.sh"
        exit 1
    fi
}

set_cstate() {
    local config="$1"
    if [ "$config" = "c6off" ]; then
        log "Setting C6: DISABLED"
        maybe_run "bash '$SCRIPT_DIR/c6_disable.sh'"
    else
        log "Setting C6: ENABLED"
        maybe_run "bash '$SCRIPT_DIR/c6_enable.sh'"
    fi
    sleep 2
}

run_workload_trial() {
    local wid="$1"
    local cstate="$2"
    local trial="$3"

    local wname="${WORKLOAD_NAME[$wid]}"
    local trace_dir="$TRACES_DIR/${wname}_${cstate}_trial${trial}"
    local wl_trace="$trace_dir/workload_traces"

    log "=== $wid ($wname) | $cstate | trial $trial ==="
    mkdir -p "$wl_trace"

    # Build workload command with output dir
    local wl_cmd="${WORKLOAD_CMD[$wid]} --output '$wl_trace'"

    # Build orchestrator command
    local orch_cmd="sudo $PYTHON $ORCHESTRATOR"
    orch_cmd+=" --cmd \"$wl_cmd\""
    orch_cmd+=" --output '$trace_dir'"
    orch_cmd+=" --workload_tag $wid"
    orch_cmd+=" --cstate_config $cstate"
    orch_cmd+=" --interval_ms $INTERVAL_MS"
    [ -n "$SKIP_FTRACE" ] && orch_cmd+=" --skip_ftrace"

    maybe_run "$orch_cmd"
    log "=== Done: $wid $cstate trial$trial -> $trace_dir ==="
}

# ---- Pre-flight checks ----
log "=== Agentic Workload Profiling Experiment Runner ==="
log "Workloads: $WORKLOADS | Trials: $TRIALS | Model: $MODEL"

if [ -z "$DRY_RUN" ]; then
    if [ "$EUID" -ne 0 ]; then
        log "WARNING: Not running as root. C-state control and ftrace may fail."
        log "Recommend: sudo bash run_experiments.sh"
    fi
    check_vllm
fi

# ---- Parse workload list ----
IFS=',' read -ra WL_LIST <<< "$WORKLOADS"

# ---- Main experiment loop ----
for CSTATE in "${CSTATE_CONFIGS[@]}"; do
    for WID in "${WL_LIST[@]}"; do
        WID=$(echo "$WID" | tr -d ' ')
        if [ -z "${WORKLOAD_CMD[$WID]+x}" ]; then
            log "Unknown workload ID: $WID (valid: A1 A2 A3 A4 A5)"
            continue
        fi

        # Set C-state for this config
        set_cstate "$CSTATE"

        # Cool-down before starting
        log "Cool-down: 10s sleep before workload"
        [ -z "$DRY_RUN" ] && sleep 10

        for TRIAL in $(seq 1 $TRIALS); do
            run_workload_trial "$WID" "$CSTATE" "$TRIAL"
            log "Cool-down: 15s between trials"
            [ -z "$DRY_RUN" ] && sleep 15
        done
    done
done

# ---- Re-enable C6 at end ----
log "Re-enabling C6 (cleanup)"
maybe_run "bash '$SCRIPT_DIR/c6_enable.sh'"

log "=== ALL EXPERIMENTS COMPLETE ==="
log "Traces stored in: $TRACES_DIR"
log "Next: run python3 analysis/summarize_runs.py --traces_dir $TRACES_DIR"
