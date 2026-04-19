# e_next analysis summary

## Idle distributions
- memcached: C6=2.76%, <276us=97.30%, p99=3932.0us
- redis: C6=31.49%, <276us=74.07%, p99=7936.0us
- dlrm: C6=95.87%, <276us=8.52%, p99=1097582.8us

## Oracle gap
- Memcached shallow miss rate: 0.05%
- DLRM shallow miss rate: 0.92%

## Unified EDP
- Formula: `(cpu_w + gpu_w) * duration_s^2`
- Rows written: 14

## IRQ experiment artifacts
- `control` per-core C6: memcached_irq_control_per_core_c6.csv
- `steered` per-core C6: memcached_irq_steered_per_core_c6.csv

## Stress sweep
- Summary rows: 5
