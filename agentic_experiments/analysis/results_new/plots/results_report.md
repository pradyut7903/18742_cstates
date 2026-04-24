# Agentic Workload Profiling Results

## Key Metrics Summary
| workload      | cstate_config   |   duration_s |   cstate_C6_residency_pct |   total_power_W |   gpu_util_avg_pct |   mem_used_peak_GB |   llm_avg_duration_s |   tool_avg_duration_s |
|:--------------|:----------------|-------------:|--------------------------:|----------------:|-------------------:|-------------------:|---------------------:|----------------------:|
| A1            | c6off           |        44.69 |                      0    |           73.41 |              62.8  |               6.54 |                 0.23 |                  0.15 |
| A1            | c6on            |        44.65 |                     99.6  |           70.37 |              62.78 |               6.58 |                 0.22 |                  0.16 |
| A1_AppAC_Both | c6on            |        15.72 |                     12.48 |          157.61 |              22.02 |               6.72 |                 0.33 |                  0.16 |
| A1_AppA_QoS   | c6on            |        15.34 |                     32.31 |          118.29 |              21.28 |               6.68 |                 0.29 |                  0.18 |
| A1_AppC_Align | c6on            |        15.63 |                     13.23 |          158.1  |              21.46 |               6.69 |                 0.32 |                  0.16 |
| A1_Baseline   | c6on            |        14.88 |                     16.84 |          nan    |              21.21 |               7.42 |                 0.29 |                  0.16 |
| A2            | c6off           |        20.3  |                      0    |           82.72 |              62.45 |               7.3  |                 0.4  |                  0.02 |
| A2            | c6on            |        20.45 |                     99.66 |           79.3  |              62.25 |               7.35 |                 0.4  |                  0.02 |
| A3            | c6off           |        11.92 |                      0    |           83.77 |              64.55 |               6.53 |                 0.55 |                  0.1  |
| A3            | c6on            |        12.11 |                     99.62 |           80.06 |              63.21 |               6.53 |                 0.55 |                  0.1  |
| A4            | c6off           |        36.8  |                      0    |           81.89 |              75.36 |               6.52 |                 1.1  |                  0.02 |
| A4            | c6on            |        38.1  |                     99.49 |           78.16 |              74.58 |               6.57 |                 1.21 |                  0.02 |
| A5            | c6off           |        24.8  |                      0    |           83.35 |              76.13 |               6.52 |                 0.62 |                nan    |
| A5            | c6on            |        22.48 |                     99.55 |           80.34 |              74.87 |               6.58 |                 0.59 |                nan    |

## Visualizations Generated
- `cstate_residency.png`: C6 sleep states by workload
- `duration_and_energy.png`: Performance and Power overhead of C-states
- `latency_breakdown.png`: Bottleneck analysis (LLM vs Tools)
- `resource_utilization.png`: GPU and Memory usage patterns
- `scaling_experiments.png`: Throughput vs Latency under concurrency
- `concurrency_power_moat.png`: Power optimization and C-state alignment via concurrency


