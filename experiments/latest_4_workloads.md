# C-State Experiment — Full Metrics Tables

**Hardware:** 2× Intel Xeon E5-2667 v4 @ 3.2 GHz (32 logical CPUs) · 4× Tesla V100-SXM2-16GB  
**Node:** `sorendu@c4130-110133.wisc.cloudlab.us` · CloudLab Wisconsin  
**Design:** C6 disabled (`c6off`) vs C6 enabled (`c6on`) · 3 trials each · no CPU pinning  
**Date:** 2026-04-17

---

## Cross-Workload Summary


| Workload                        | C6-off Runtime | C6-on Runtime | Perf Delta       | CPU Power Saved | C6 Residency (on) |
| ------------------------------- | -------------- | ------------- | ---------------- | --------------- | ----------------- |
| RL (GRPO / TinyLlama)           | 68.3s ±0.3     | 67.3s ±0.2    | **+1.5% faster** | 8.5 W (12.2%)   | 99.5%             |
| GAN (WGAN-GP / CIFAR-10)        | 51.3s ±0.8     | 56.3s ±2.8    | **−9.7% slower** | 8.1 W (12.6%)   | 97.1%             |
| GNN (GraphSAGE / ogbn-products) | 251.9s ±19.9   | 245.6s ±4.7   | **+2.5% faster** | 8.4 W (10.2%)   | 99.0%             |
| vLLM (TinyLlama, rate=3 req/s)  | 94.4s ±0.3     | 94.0s ±0.1    | **+0.4% faster** | 7.3 W (7.2%)    | 97.4%             |


> Perf delta = (C6off − C6on) / C6off × 100. Positive = C6-on is faster.

---

## 1 · RL — GRPO Training / TinyLlama-1.1B

> 15 steps · batch=4 · 4 generations · max_completion_length=64

### 1a · Performance & C-State Residency


| Metric                   | C6 OFF     | C6 ON      | Delta                     |
| ------------------------ | ---------- | ---------- | ------------------------- |
| **Runtime (wall clock)** | 68.3s ±0.3 | 67.3s ±0.2 | +1.5% faster              |
| POLL residency           | 0.0%       | 0.0%       | —                         |
| C1 residency             | 0.07%      | 0.02%      |                           |
| C1E residency            | **99.93%** | 0.16%      | dominant idle state flips |
| C3 residency             | 0.0%       | 0.30%      |                           |
| **C6 residency**         | 0.0%       | **99.53%** |                           |


### 1b · GPU Metrics (4× V100, total/mean across GPUs)


| Metric                | C6 OFF     | C6 ON          | Delta     |
| --------------------- | ---------- | -------------- | --------- |
| Utilization — mean    | 5.0%       | 5.0%           | —         |
| Utilization — peak    | 12.5%      | 18.8%          | +6.3 pp   |
| **Power draw — mean** | 228.2 W    | **244.1 W**    | +15.9 W   |
| Power draw — peak     | 290.2 W    | 312.4 W        | +22.2 W   |
| **SM clock — mean**   | 1171.5 MHz | **1237.1 MHz** | +65.6 MHz |
| SM clock — peak       | 1379.5 MHz | 1475.2 MHz     | +95.7 MHz |
| VRAM used — mean      | 5883 MiB   | 5871 MiB       | —         |


### 1c · CPU Power (RAPL)


| Metric               | C6 OFF     | C6 ON      | Delta               |
| -------------------- | ---------- | ---------- | ------------------- |
| Socket 0 — mean      | 39.8 W     | 34.8 W     | −5.0 W              |
| Socket 0 — peak      | 54.7 W     | 45.6 W     |                     |
| Socket 1 — mean      | 29.6 W     | 26.2 W     | −3.4 W              |
| Socket 1 — peak      | 46.2 W     | 44.9 W     |                     |
| **Total CPU — mean** | **69.4 W** | **60.9 W** | **−8.5 W (−12.2%)** |
| Total CPU — peak     | 100.8 W    | 89.0 W     |                     |


### 1d · CPU Frequency


| Metric          | C6 OFF    | C6 ON     |
| --------------- | --------- | --------- |
| All CPUs — mean | 1.989 GHz | 1.954 GHz |
| Socket 0 — mean | 2.000 GHz | 1.940 GHz |
| Socket 1 — mean | 1.977 GHz | 1.968 GHz |


---

## 2 · GAN — WGAN-GP Training / CIFAR-10

> 300 generator iterations · n_critic=5 · batch=64 · latent_dim=128

### 2a · Performance & C-State Residency


| Metric                   | C6 OFF     | C6 ON      | Delta            |
| ------------------------ | ---------- | ---------- | ---------------- |
| **Runtime (wall clock)** | 51.3s ±0.8 | 56.3s ±2.8 | **−9.7% slower** |
| POLL residency           | 0.0%       | 0.0%       |                  |
| C1 residency             | 1.72%      | 0.85%      |                  |
| C1E residency            | **98.10%** | 0.55%      |                  |
| C3 residency             | 0.0%       | 1.49%      |                  |
| **C6 residency**         | 0.18%      | **97.11%** |                  |


### 2b · GPU Metrics (4× V100)


| Metric             | C6 OFF         | C6 ON           | Delta   |
| ------------------ | -------------- | --------------- | ------- |
| Utilization — mean | 9.9% ±0.2      | 9.0% ±0.4       | −0.9 pp |
| Utilization — peak | 22.4%          | 17.4%           |         |
| Power draw — mean  | 234.0 W ±1.4   | 229.4 W ±2.4    | −4.6 W  |
| Power draw — peak  | 314.6 W        | 308.1 W         |         |
| SM clock — mean    | 385.2 MHz ±4.8 | 385.0 MHz ±10.2 | ≈ same  |
| SM clock — peak    | 483.8 MHz      | 483.8 MHz       |         |
| VRAM used — mean   | 407.9 MiB      | 408.3 MiB       | —       |


### 2c · CPU Power (RAPL)


| Metric               | C6 OFF          | C6 ON           | Delta               |
| -------------------- | --------------- | --------------- | ------------------- |
| Socket 0 — mean      | 34.8 W ±0.5     | 30.9 W ±0.1     | −3.9 W              |
| Socket 0 — peak      | 49.8 W          | 42.9 W          |                     |
| Socket 1 — mean      | 29.5 W ±0.9     | 25.4 W ±0.2     | −4.1 W              |
| Socket 1 — peak      | 42.3 W          | 39.9 W          |                     |
| **Total CPU — mean** | **64.4 W ±1.3** | **56.3 W ±0.3** | **−8.1 W (−12.6%)** |
| Total CPU — peak     | 90.9 W          | 79.4 W          |                     |


### 2d · CPU Frequency


| Metric          | C6 OFF           | C6 ON            |
| --------------- | ---------------- | ---------------- |
| All CPUs — mean | 1.886 GHz ±0.046 | 1.816 GHz ±0.028 |
| Socket 0 — mean | 1.882 GHz        | 1.784 GHz        |
| Socket 1 — mean | 1.890 GHz        | 1.849 GHz        |


---

## 3 · GNN — GraphSAGE Training / ogbn-products

> 2 epochs · 100 steps/epoch · batch=1024 · fan-out 15-10-5 · 4 workers  
> ⚠ Trial 1 C6-off runtime is inflated by ~33s cold NFS page-cache penalty (see variance note)

### 3a · Performance & C-State Residency


| Metric                           | C6 OFF       | C6 ON       | Delta        |
| -------------------------------- | ------------ | ----------- | ------------ |
| **Runtime (wall clock)**         | 251.9s ±19.9 | 245.6s ±4.7 | +2.5% faster |
| Runtime (warm cache only, t2+t3) | 240.4s ±1.7  | —           | —            |
| POLL residency                   | 0.0%         | 0.0%        |              |
| C1 residency                     | 0.10%        | 0.06%       |              |
| C1E residency                    | **99.90%**   | 0.09%       |              |
| C3 residency                     | 0.0%         | 0.81%       |              |
| **C6 residency**                 | 0.0%         | **99.03%**  |              |


### 3b · GPU Metrics (4× V100)


| Metric              | C6 OFF              | C6 ON              | Delta         |
| ------------------- | ------------------- | ------------------ | ------------- |
| Utilization — mean  | 2.4% ±0.3           | 2.5% ±0.1          | ≈ same        |
| Utilization — peak  | 25.0%               | 25.0%              |               |
| Power draw — mean   | 196.0 W ±2.7        | 198.0 W ±0.6       | +2.0 W        |
| Power draw — peak   | 386.1 W             | 379.6 W            |               |
| **SM clock — mean** | **449.4 MHz ±17.2** | **460.1 MHz ±1.0** | **+10.7 MHz** |
| SM clock — peak     | 483.8 MHz           | 483.8 MHz          |               |
| VRAM used — mean    | 7668 MiB            | 9930 MiB           | +2262 MiB     |


### 3c · CPU Power (RAPL)


| Metric               | C6 OFF          | C6 ON           | Delta               |
| -------------------- | --------------- | --------------- | ------------------- |
| Socket 0 — mean      | 45.3 W ±0.7     | 40.2 W ±1.3     | −5.1 W              |
| Socket 0 — peak      | 80.4 W          | 78.7 W          |                     |
| Socket 1 — mean      | 37.1 W ±1.6     | 33.7 W ±1.5     | −3.4 W              |
| Socket 1 — peak      | 67.8 W          | 56.8 W          |                     |
| **Total CPU — mean** | **82.4 W ±1.4** | **74.0 W ±0.5** | **−8.4 W (−10.2%)** |
| Total CPU — peak     | 146.1 W         | 129.9 W         |                     |


### 3d · CPU Frequency


| Metric          | C6 OFF           | C6 ON            |
| --------------- | ---------------- | ---------------- |
| All CPUs — mean | 2.135 GHz ±0.021 | 2.110 GHz ±0.024 |
| Socket 0 — mean | 2.202 GHz        | 2.159 GHz        |
| Socket 1 — mean | 2.067 GHz        | 2.061 GHz        |


---

## 4 · vLLM — TinyLlama-1.1B Inference

> Poisson arrivals · rate=3 req/s · 90s · prompt 32–256 tokens · output 64–192 tokens  
> Tensor parallel = 4 GPUs · vLLM 0.19.0

### 4a · Performance & C-State Residency


| Metric               | C6 OFF     | C6 ON      | Delta            |
| -------------------- | ---------- | ---------- | ---------------- |
| **Client duration**  | 94.4s ±0.3 | 94.0s ±0.1 | +0.4% faster     |
| Requests served      | 275        | 275        | same             |
| Mean request latency | ~3.4s      | ~2.8s      | **−18% latency** |
| POLL residency       | 0.0%       | 0.0%       |                  |
| C1 residency         | 0.10%      | 0.14%      |                  |
| C1E residency        | **99.90%** | 0.54%      |                  |
| C3 residency         | 0.0%       | 1.97%      |                  |
| **C6 residency**     | 0.0%       | **97.35%** |                  |


### 4b · GPU Metrics (4× V100)


| Metric                 | C6 OFF          | C6 ON            | Delta         |
| ---------------------- | --------------- | ---------------- | ------------- |
| **Utilization — mean** | **74.9% ±5.1**  | **75.0% ±4.9**   | ≈ same        |
| Utilization — peak     | 82.2%           | 87.7%            | +5.5 pp       |
| Power draw — mean      | 296.4 W ±1.2    | 296.8 W ±5.4     | ≈ same        |
| Power draw — peak      | 414.1 W         | 438.8 W          | +24.7 W       |
| SM clock — mean        | 1483.1 MHz ±7.4 | 1481.0 MHz ±15.3 | ≈ same        |
| **SM clock — peak**    | **1504.9 MHz**  | **1530.0 MHz**   | **+25.1 MHz** |
| VRAM used — mean       | 57984 MiB       | 57984 MiB        | —             |


### 4c · CPU Power (RAPL)


| Metric               | C6 OFF           | C6 ON           | Delta              |
| -------------------- | ---------------- | --------------- | ------------------ |
| Socket 0 — mean      | 53.5 W ±1.7      | 48.4 W ±2.4     | −5.1 W             |
| Socket 0 — peak      | 56.2 W           | 51.9 W          |                    |
| Socket 1 — mean      | 47.9 W ±3.1      | 45.7 W ±3.3     | −2.2 W             |
| Socket 1 — peak      | 54.0 W           | 52.2 W          |                    |
| **Total CPU — mean** | **101.4 W ±4.9** | **94.1 W ±4.2** | **−7.3 W (−7.2%)** |
| Total CPU — peak     | 106.5 W          | 99.9 W          |                    |


### 4d · CPU Frequency


| Metric          | C6 OFF           | C6 ON            |
| --------------- | ---------------- | ---------------- |
| All CPUs — mean | 2.297 GHz ±0.079 | 2.214 GHz ±0.087 |
| Socket 0 — mean | 2.342 GHz        | 2.236 GHz        |
| Socket 1 — mean | 2.252 GHz        | 2.193 GHz        |


---

## Notes

- **GPU power** is the total across all 4 V100s (sum, not mean per GPU)
- **CPU power** is RAPL package power, both sockets combined
- **CPU frequency** is `scaling_cur_freq`, mean across all 32 logical CPUs at 250 ms intervals
- **C-state residency** is computed from cpuidle `time_us` counters (pre/post snapshot), averaged across all 32 CPUs and all 3 trials
- **RL RAPL and CPU freq** are from a dedicated single-trial power-monitor run; RL C-state, runtime, and GPU are from the 3-trial 2×2 experiment
- **GNN variance**: the ±19.9s std on C6-off is driven by trial 1's cold NFS page-cache miss (+33s). Warm-cache trials give ±1.7s, comparable to C6-on
- **vLLM latency** (−18%) is from the load-generator client log; the 94s client duration measures the Poisson injection window, not mean latency

