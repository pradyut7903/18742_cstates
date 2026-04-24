# Agentic Workload Profiling Results

## Key Metrics Summary
| workload      | cstate_config   |   duration_s |   cstate_C6_residency_pct |   total_power_W |   gpu_util_avg_pct |   mem_used_peak_GB |   llm_avg_duration_s |   tool_avg_duration_s |
|:--------------|:----------------|-------------:|--------------------------:|----------------:|-------------------:|-------------------:|---------------------:|----------------------:|
| A1_AppAC_Both | c6on            |        61.04 |                      4.75 |        -4101.32 |               4.95 |               4.32 |                 1.48 |                  0.16 |
| A1_AppA_QoS   | c6on            |        59.1  |                     25.04 |          119.79 |               4.64 |               4.33 |                 1.47 |                  0.17 |
| A1_AppC_Align | c6on            |        51.73 |                     98.04 |           69.32 |               5.46 |               4.33 |                 1.3  |                  0.18 |
| A1_Baseline   | c6on            |        50.24 |                     98.37 |           69.36 |               5.82 |               4.32 |                 1.16 |                  0.18 |

## Visualizations Generated
- `cstate_residency.png`: C6 sleep states by workload
- `duration_and_energy.png`: Performance and Power overhead of C-states
- `latency_breakdown.png`: Bottleneck analysis (LLM vs Tools)
- `resource_utilization.png`: GPU and Memory usage patterns
- `scaling_experiments.png`: Throughput vs Latency under concurrency
- `concurrency_power_moat.png`: Power optimization and C-state alignment via concurrency
- `engineering_optimizations.png`: POLL vs C6 split, power, and tool latency for the four optimization strategies


