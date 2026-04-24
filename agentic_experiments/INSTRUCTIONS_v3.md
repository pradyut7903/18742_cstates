# Agentic Workload Profiling — V3 (Clean Data Collection for Workload A1)

This document covers the instructions for running the newly implemented concurrent workloads, focusing entirely on a clean, non-polluted data collection run exclusively for Workload A1 (`react_hotpotqa`). 

---

## PART 1: Running the Concurrency Baseline (A1 Only)

We have upgraded Workload A1 to support true host-side concurrency via Python's `ThreadPoolExecutor`. For this V3 experiment, we isolate the execution to just A1 to maintain clean data.

### 1. Execute the Scaling Sweep
Run the new bash script which sweeps through concurrency levels `1, 2, 4, 8, 16` for **Workload A1 only**. All data is directed to new `v3` directories to prevent overwriting older experiments.

```bash
sudo bash run_concurrency_scaling.sh \
    --vllm_url http://localhost:8000 \
    --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
    --workloads A1 \
    --traces_dir traces_v3/
```

*Note: This will take less time than the full suite, focusing only on A1.*

### 2. Generate the Analysis and Plots
Once the runs complete, aggregate the data into our clean V3 output folder:

```bash
# 1. Parse raw traces into a summary table
~/agentic_venv/bin/python3 analysis/summarize_runs.py \
    --traces_dir traces_v3/ \
    --output analysis/results_v3/

# 2. Generate the visualization plots
~/agentic_venv/bin/python3 analysis/plot_metrics.py \
    --input analysis/results_v3/summary_table.csv \
    --output_dir analysis/results_v3/plots
```

Look at `analysis/results_v3/plots/concurrency_power_moat.png`. You will see how increasing host concurrency aligns the CPU idle windows (while waiting for vLLM continuous batching), pushing C6 residency higher and flattening the power curve.

---

## PART 2: The Engineering Direction (The "Moat")

While simply turning on concurrency improves power efficiency, it is just a configuration change. To build a true, defensible engineering project, we need to address a fundamental flaw in modern operating systems when dealing with Agentic AI.

### The Problem: The "Semantic Gap" in the OS Governor
CPU C-states are managed by the OS `cpuidle` governor (usually `menu` or `teo` on Linux). The governor is **reactive**—it looks at the length of the *last few* idle periods to guess how long the *next* idle period will be. 

Agentic workloads are highly erratic and completely destroy the governor's predictive heuristics:
1. **Short Idle (Tool Execution):** The CPU might execute a fast Python `math` tool, sleep for 2ms while waiting for an OS pipe, then wake up. 
2. **Long Idle (LLM Inference):** The CPU sends an HTTP request to vLLM, and the GPU takes 800ms to generate the tokens. 
3. **Erratic Network I/O (Web Search):** A LangChain agent scraping Wikipedia might sleep for 50ms, wake up for a packet, sleep for 10ms, etc.

Because the governor is guessing blind, it makes two fatal mistakes:
*   **The Latency Penalty:** It guesses a long idle, drops to C6, but the tool returns in 2ms. The CPU takes a massive latency hit waking up from C6, slowing down the agent.
*   **The Power Waste:** It guesses a short idle (because the agent just did 5 fast tool calls), so it stays in C1. But the agent is actually waiting 2 seconds for the LLM! The CPU burns massive amounts of power in C1 when it should have been in C6.

### The Solution: "Agent-Aware Application-Driven C-State Hinting"
Your engineering moat is to build a system that bridges this semantic gap. The orchestrator (LangChain/ReAct) *knows exactly* what it is about to do. It shouldn't let the OS guess; it should **tell the OS what power state to use.**

Here are three concrete engineering approaches to build this, ranked from easiest to most complex:

#### Approach A: The `pm_qos` Context Manager (User-space)
Linux exposes a Quality of Service (QoS) interface via `/dev/cpu_dma_latency`. By opening this file and writing a microsecond value, a process can dictate the maximum allowable C-state wakeup latency for the whole system.
*   **The Build:** You write a Python library (e.g., `agentic_power_qos`) that provides context managers.
*   **Implementation:**
    ```python
    # When executing a fast, latency-sensitive tool:
    with qos.require_low_latency(max_us=10):  # Blocks C6, forces C0/C1
        execute_python_subprocess()
    
    # When waiting for a heavy LLM generation:
    with qos.allow_deep_sleep(): # Removes constraints, forces immediate C6 drop
        client.chat.completions.create(...)
    ```
*   **The Win:** You completely eliminate C6 wakeup penalties during tool execution (speeding up the agent), while guaranteeing maximum power savings during LLM inference.

#### Approach B: eBPF-based Socket Interception (Kernel-space)
Instead of modifying the LangChain/Agent code directly (which requires framework buy-in), you build an eBPF (Extended Berkeley Packet Filter) program that monitors the agent's network sockets.
*   **The Build:** An eBPF probe hooks into `tcp_sendmsg` and `tcp_recvmsg`. 
*   **Implementation:** When the probe sees an HTTP POST request bound for the vLLM server port (8000), it immediately overrides the `cpuidle` subsystem to forcefully drop the requesting CPU core into C6. The moment `tcp_recvmsg` sees the first byte of the LLM's response, the eBPF program wakes the core up to C0 *before* the Python process even gets scheduled.
*   **The Win:** Zero-code-change power optimization. You can claim you built an "Agentic AI Power Hypervisor."

#### Approach C: Dynamic Thread Alignment & Micro-batching (Orchestrator-space)
Even with concurrency, threads still drift out of sync. Thread 1 might be searching the web while Thread 2 is calling the LLM. 
*   **The Build:** You build a custom Agent Orchestrator queue. 
*   **Implementation:** Instead of firing LLM requests immediately, the orchestrator pauses threads that need the LLM for a few milliseconds until a "batch" of threads is ready. It then releases them all at the exact same millisecond. 
*   **The Win:** This creates artificial, perfectly aligned "mega-idle" windows on the CPU, guaranteeing that *all* cores drop into package-level C6 (PC6) simultaneously, rather than keeping the package awake because one core was out of sync.

### Why this is a Moat
Very few people are looking at the intersection of OS Power Management (`cpuidle`/`pm_qos`) and Agentic AI frameworks. Papers 1 and 2 point out that the CPU/GPU overlap is inefficient, but their solutions are mostly "buy a different CPU" or "use a different batch size." 

By building **Application-Driven C-State Hinting** (via `pm_qos` or eBPF), you are writing the first active software bridge that optimizes power consumption for unpredictable agentic workloads without sacrificing latency.

---

## PART 3: Executing the Engineering Implementations (Concurrency = 8)

We will evaluate the 3 engineering approaches (QoS, Alignment) specifically at a fixed **concurrency level of 8**, which provides a strong baseline for observing power optimizations in A1. 

We have successfully implemented the foundation for the 3 engineering approaches in the `optimizations/` directory:
1. `qos_manager.py` (Approach A)
2. `ebpf_qos.py` (Approach B)
3. `batch_aligner.py` (Approach C)

We have also updated Workload A1 (`react_hotpotqa.py`) to natively utilize Approach A and Approach C via CLI flags (`--enable_qos` and `--enable_aligner`).

### Agent Execution Instructions

To collect the final data demonstrating the power gains of our optimizations, an agent should execute the `run_optimizations.sh` script, targeting the V3 directories and locking concurrency to 8.

1. **Start the vLLM Server** in a separate terminal (if not already running):
   ```bash
   ~/vllm_venv/bin/python3 -m vllm.entrypoints.openai.api_server \
       --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
       --port 8000 --max-model-len 2048 --gpu-memory-utilization 0.9
   ```

2. **Run the Optimizations Sweep (Concurrency = 8)**:
   ```bash
   sudo bash run_optimizations.sh \
       --workloads A1 \
       --concurrency 8 \
       --traces_dir traces_v3/
   ```

3. **Analyze the Final Data**:
   Check the final summary metrics outputted in `analysis/results_v3/summary_table.csv`.
   Look specifically at the runs tagged `A1_Baseline`, `A1_AppA_QoS`, `A1_AppC_Align`, and `A1_AppAC_Both`.
   - **Hypothesis A (QoS):** Expect `tool_avg_duration_s` to decrease in `A1_AppA_QoS` compared to Baseline because C6 exit latencies are avoided during tool execution.
   - **Hypothesis C (Batch Alignment):** Expect `cstate_C6_residency_pct` to increase and `total_power_W` to decrease in `A1_AppC_Align` compared to Baseline, due to aligned mega-idle windows.
   - **Hypothesis A+C:** Expect the lowest power and lowest tool latency combined.

*(Note: Approach B (eBPF) is provided as a standalone daemon in `optimizations/ebpf_qos.py` but requires `bpfcc-tools` to execute. It can be run independently alongside the baseline to observe kernel-level QoS routing without workload code modifications).*
