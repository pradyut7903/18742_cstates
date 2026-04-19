# Experiment Instructions: Workload Survey + Governor Contributions
**Date:** April 13, 2026
**Machine:** `ssh sorendu@c240g5-110203.wisc.cloudlab.us`
**Goal:** (1) Survey additional workloads for C6 residency, (2) run experiments for the two proposed governor contributions (P-state × C-state joint optimization, Package C-state coordination).

---

## 0. Environment Reference

```
PRADYUT="/users/sorendu/pradyut"
TOOLKIT="$PRADYUT/profiling_toolkit"
WORKLOAD="$PRADYUT/workload"
RESULTS="$PRADYUT/experiments/results"
VLLM_VENV="$PRADYUT/vllm_venv"
GAN_VENV="/proj/cpu-utilization-PG0/gan_venv"

export PATH=/usr/local/cuda-12.4/bin:$PATH
export LD_LIBRARY_PATH=/usr/local/cuda-12.4/lib64:$LD_LIBRARY_PATH
```

### Hardware summary
- **CPU:** Intel Xeon Silver 4114 × 2 sockets (10 cores × 2 HT = 40 logical CPUs)
  - Socket-0: CPUs 0-9, 20-29 | Socket-1: CPUs 10-19, 30-39
  - Base 2.20 GHz, Boost 3.00 GHz
  - C-states: POLL, C1, C1E, C6 (state3). C6 target_residency=276µs, exit_latency=92µs
- **GPU:** Tesla P100-PCIE-12GB (SM 6.0), attached to socket-0
- **Kernel:** Linux 5.15.0-168-generic
- **Governors:** menu (cpuidle), intel_pstate (cpufreq), intel_idle (driver)

### Existing virtual environments
| VEnv | Path | Has |
|------|------|-----|
| `vllm_venv` | `$PRADYUT/vllm_venv/` | torch, transformers, fastapi, uvicorn, matplotlib, numpy, requests |
| `rl_venv` | `$PRADYUT/rl_venv/` | torch, trl, transformers |
| `gan_venv` | `/proj/cpu-utilization-PG0/gan_venv/` | torch, torchvision |
| `gnn_venv` | `/proj/cpu-utilization-PG0/gnn_venv/` | torch, torch_geometric, ogb |

### Profiler invocation pattern
Every experiment uses the same profiler wrapper:
```bash
sudo "$PYTHON" "$TOOLKIT/profile_orchestrator.py" \
    --cmd "WORKLOAD_COMMAND_HERE" \
    --output "$RESULTS/EXPERIMENT_DIR/CONDITION_DIR" \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
```
This produces: `idle_events.csv`, `rapl_trace.csv`, `gpu_trace.csv`, `cstate_trace.csv`, `cpuidle_before.json`, `cpuidle_after.json`, `msr_state.json`, `run_metadata.json`, `training_output.log`.

### C-state control
```bash
# Enable C6 on all cores
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done

# Disable C6 on all cores
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done

# Verify
cat /sys/devices/system/cpu/cpu0/cpuidle/state3/disable
```

### Disk management
Check disk before and after each experiment: `df -h /`
After each profiled run, delete large ftrace files if they weren't auto-cleaned:
```bash
rm -f $RESULTS/*/ftrace_trace.dat $RESULTS/*/ftrace_report.txt
```

---

# PART 1: NEW WORKLOAD SURVEY (C6 Residency Check)

**Purpose:** Test additional workload types to check if ANY workload produces a different C6 residency pattern than the 94-96% we've seen. Each workload gets 2 runs: C6-off and C6-on.

**What to record for each workload:**
1. C6 selection % (from `idle_events.csv`)
2. Mean idle duration (from `idle_events.csv`)
3. CPU power savings (from `rapl_trace.csv`)
4. GPU power/utilization change (from `gpu_trace.csv`)
5. Performance metric (workload-specific: throughput, latency, runtime)

---

## W1: Memcached — High-Rate Key-Value Serving (Non-ML, CPU-only)

**Why this workload:** The Yawn paper (APSys 2019) demonstrated the menu governor increases Memcached P99 latency by 40%. The governor ignores network I/O patterns entirely. This is a documented governor failure case and is non-ML, broadening the project scope.

**Expected idle pattern:** At high request rates (100K+ ops/sec), CPU processes requests with sub-millisecond idle gaps driven by network interrupts. The governor's network I/O blindness should cause measurable mistakes.

### Setup

```bash
# Install memcached (system package)
sudo apt-get update && sudo apt-get install -y memcached

# Install memtier_benchmark (Redis Labs' benchmark tool, works with memcached)
sudo apt-get install -y build-essential autoconf automake libpcre3-dev libevent-dev pkg-config zlib1g-dev libssl-dev
cd /tmp
git clone https://github.com/RedisLabs/memtier_benchmark.git
cd memtier_benchmark
autoreconf -ivf
./configure
make -j$(nproc)
sudo make install
cd -
```

### Run (no GPU involved — CPU-only workload)

```bash
# Start memcached on socket-0, 4 threads, 1GB memory, port 11211
taskset -c 0-3 memcached -t 4 -m 1024 -p 11211 -u $(whoami) -d
sleep 2

# Populate with 1M keys first
memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text \
    --clients=10 --threads=4 --requests=25000 --data-size=256 \
    --key-pattern=P:P --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:0 --hide-histogram

# Benchmark: high-rate mixed read/write
# This is the workload command to wrap with the profiler
MEMCACHED_CMD="memtier_benchmark --server=localhost --port=11211 --protocol=memcache_text \
    --clients=50 --threads=8 --test-time=120 --data-size=256 \
    --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:1 --hide-histogram"
```

### Profiled runs

```bash
# Run 1: C6 OFF
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$MEMCACHED_CMD" \
    --output $RESULTS/e_memcached/c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# Run 2: C6 ON
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$MEMCACHED_CMD" \
    --output $RESULTS/e_memcached/c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# Cleanup
killall memcached 2>/dev/null
```

### Key metrics to extract
- Memtier output: ops/sec, P50/P99/P999 latency (in `training_output.log`)
- `idle_events.csv`: C-state distribution, especially events < 276µs
- `rapl_trace.csv`: CPU power difference (no GPU involvement)

---

## W2: Redis — High-Rate Key-Value Serving (Non-ML, CPU-only)

**Why this workload:** Same governor blind spot as Memcached (network I/O ignored), but different implementation (single-threaded event loop vs multi-threaded). Provides a second non-ML data point.

### Setup

```bash
# Install redis
sudo apt-get install -y redis-server redis-tools
# memtier_benchmark already installed from W1
```

### Run

```bash
# Start redis on socket-0
taskset -c 0 redis-server --port 6379 --daemonize yes --save "" --appendonly no
sleep 2

# Populate
memtier_benchmark --server=localhost --port=6379 --protocol=redis \
    --clients=10 --threads=4 --requests=25000 --data-size=256 \
    --key-pattern=P:P --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:0 --hide-histogram

# Benchmark command for profiler
REDIS_CMD="memtier_benchmark --server=localhost --port=6379 --protocol=redis \
    --clients=50 --threads=8 --test-time=120 --data-size=256 \
    --key-pattern=R:R --key-minimum=1 --key-maximum=1000000 \
    --ratio=1:1 --hide-histogram"
```

### Profiled runs
Same pattern as W1: run with C6 off, then C6 on, wrapping `$REDIS_CMD` with the profiler.

```bash
# C6 OFF
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$REDIS_CMD" \
    --output $RESULTS/e_redis/c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# C6 ON
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$REDIS_CMD" \
    --output $RESULTS/e_redis/c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# Cleanup
redis-cli shutdown 2>/dev/null
```

---

## W3: Whisper Streaming Inference (ML, GPU)

**Why this workload:** CPU preprocesses audio chunks, GPU runs encoder/decoder. Idle = GPU inference time, which varies by audio content (silence=short, speech=long). Potentially bimodal.

### Setup

```bash
# Create a new venv or use vllm_venv
source $VLLM_VENV/bin/activate
pip install openai-whisper soundfile

# Download a test audio file (~5-10 minutes of speech)
# Use a LibriSpeech sample or any WAV file
wget -O /tmp/test_audio.wav "https://www.openslr.org/resources/12/test-clean.tar.gz" 2>/dev/null || true
# If download fails, generate synthetic audio:
python3 -c "
import numpy as np, struct, wave
sr = 16000
dur = 300  # 5 minutes
samples = (np.random.randn(sr * dur) * 3000).astype(np.int16)
# Simulate speech: alternating loud/quiet segments
for i in range(0, len(samples), sr * 5):
    if (i // (sr*5)) % 3 == 0:  # 1 in 3 segments are 'silence'
        samples[i:i+sr*3] = (samples[i:i+sr*3] * 0.01).astype(np.int16)
with wave.open('/tmp/test_audio.wav', 'w') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes(samples.tobytes())
print('Generated /tmp/test_audio.wav')
"
```

### Create the whisper workload script

Write this to `$WORKLOAD/whisper_streaming.py`:

```python
#!/usr/bin/env python3
"""Whisper streaming inference: process audio in chunks to simulate real-time."""
import whisper, torch, numpy as np, time, json, argparse, os

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--audio", required=True)
    p.add_argument("--model_size", default="base")
    p.add_argument("--chunk_seconds", type=float, default=5.0)
    p.add_argument("--output_dir", required=True)
    args = p.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    model = whisper.load_model(args.model_size, device="cuda")

    audio = whisper.load_audio(args.audio)
    sr = 16000
    chunk_samples = int(args.chunk_seconds * sr)
    chunks = [audio[i:i+chunk_samples] for i in range(0, len(audio), chunk_samples)]

    latencies = []
    print(f"[whisper] Processing {len(chunks)} chunks of {args.chunk_seconds}s each", flush=True)
    for i, chunk in enumerate(chunks):
        t0 = time.perf_counter()
        chunk_padded = whisper.pad_or_trim(chunk)
        mel = whisper.log_mel_spectrogram(chunk_padded).to("cuda")
        with torch.no_grad():
            result = whisper.decode(model, mel)
        torch.cuda.synchronize()
        lat = (time.perf_counter() - t0) * 1000
        latencies.append(lat)
        if i % 10 == 0:
            print(f"[whisper] Chunk {i}/{len(chunks)}: {lat:.1f}ms", flush=True)

    summary = {
        "chunks": len(chunks), "chunk_seconds": args.chunk_seconds,
        "model_size": args.model_size,
        "mean_latency_ms": round(np.mean(latencies), 2),
        "p50_latency_ms": round(np.percentile(latencies, 50), 2),
        "p99_latency_ms": round(np.percentile(latencies, 99), 2),
        "total_time_s": round(sum(latencies)/1000, 2),
    }
    with open(os.path.join(args.output_dir, "whisper_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(f"[whisper] Done. Mean={summary['mean_latency_ms']:.1f}ms", flush=True)

if __name__ == "__main__":
    main()
```

### Profiled runs

```bash
WHISPER_CMD="$VLLM_VENV/bin/python3 $WORKLOAD/whisper_streaming.py \
    --audio /tmp/test_audio.wav --model_size base --chunk_seconds 5.0 \
    --output_dir $RESULTS/e_whisper/c6off/whisper_output"

# C6 OFF
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$WHISPER_CMD" \
    --output $RESULTS/e_whisper/c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# C6 ON (update output_dir in the command)
WHISPER_CMD="$VLLM_VENV/bin/python3 $WORKLOAD/whisper_streaming.py \
    --audio /tmp/test_audio.wav --model_size base --chunk_seconds 5.0 \
    --output_dir $RESULTS/e_whisper/c6on/whisper_output"

for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$WHISPER_CMD" \
    --output $RESULTS/e_whisper/c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
```

---

## W4: YOLO Video Inference Pipeline (ML, GPU)

**Why this workload:** Multi-stage GPU pipeline (detection + NMS) with variable compute per frame (depends on number of objects). CPU does preprocessing, postprocessing, NMS. Simulates autonomous driving / security camera workloads.

### Setup

```bash
source $VLLM_VENV/bin/activate
pip install ultralytics opencv-python-headless
```

### Create the workload script

Write this to `$WORKLOAD/yolo_inference.py`:

```python
#!/usr/bin/env python3
"""YOLO video inference: process synthetic frames to create multi-stage GPU pipeline."""
import torch, numpy as np, time, json, argparse, os

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--num_frames", type=int, default=3000)
    p.add_argument("--img_size", type=int, default=640)
    p.add_argument("--output_dir", required=True)
    args = p.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)

    from ultralytics import YOLO
    model = YOLO("yolov8n.pt")  # downloads ~6MB model

    latencies = []
    detections = []
    print(f"[yolo] Processing {args.num_frames} synthetic frames", flush=True)

    for i in range(args.num_frames):
        # Create frames with variable complexity:
        # sparse frames (few objects) vs dense frames (many objects)
        img = np.random.randint(0, 255, (args.img_size, args.img_size, 3), dtype=np.uint8)
        if i % 5 == 0:
            # Every 5th frame: add high-contrast rectangles (more detections, more NMS work)
            for _ in range(np.random.randint(5, 20)):
                x1, y1 = np.random.randint(0, args.img_size-100, 2)
                x2, y2 = x1 + np.random.randint(30, 100), y1 + np.random.randint(30, 100)
                img[y1:y2, x1:x2] = np.random.randint(200, 255, 3, dtype=np.uint8)

        torch.cuda.synchronize()
        t0 = time.perf_counter()
        results = model(img, verbose=False)
        torch.cuda.synchronize()
        lat = (time.perf_counter() - t0) * 1000
        latencies.append(lat)
        n_det = len(results[0].boxes) if results else 0
        detections.append(n_det)

        if i % 500 == 0:
            print(f"[yolo] Frame {i}/{args.num_frames}: {lat:.1f}ms, {n_det} detections", flush=True)

    summary = {
        "num_frames": args.num_frames,
        "mean_latency_ms": round(np.mean(latencies), 2),
        "p50_latency_ms": round(np.percentile(latencies, 50), 2),
        "p99_latency_ms": round(np.percentile(latencies, 99), 2),
        "mean_detections": round(np.mean(detections), 2),
        "fps": round(args.num_frames / (sum(latencies)/1000), 1),
    }
    with open(os.path.join(args.output_dir, "yolo_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(f"[yolo] Done. FPS={summary['fps']}, mean_lat={summary['mean_latency_ms']:.1f}ms", flush=True)

if __name__ == "__main__":
    main()
```

### Profiled runs
Same pattern: C6 off then C6 on.

```bash
YOLO_CMD="$VLLM_VENV/bin/python3 $WORKLOAD/yolo_inference.py \
    --num_frames 3000 --output_dir $RESULTS/e_yolo/c6off/yolo_output"

# C6 OFF
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$YOLO_CMD" \
    --output $RESULTS/e_yolo/c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

YOLO_CMD="$VLLM_VENV/bin/python3 $WORKLOAD/yolo_inference.py \
    --num_frames 3000 --output_dir $RESULTS/e_yolo/c6on/yolo_output"

# C6 ON
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$YOLO_CMD" \
    --output $RESULTS/e_yolo/c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
```

---

## W5: CPU-Heavy Data Augmentation Training (ML, GPU + heavy CPU)

**Why this workload:** The CPU is a bottleneck here (augmentation), creating a workload where CPU cores are frequently active with short idle gaps. This is the "CPU-active" row of the thermal coupling matrix that we're currently missing.

### Setup

```bash
source $GAN_VENV/bin/activate  # already has torch + torchvision
# torchvision should already have CIFAR-10 from previous GAN experiments
```

### Create the workload script

Write this to `$WORKLOAD/augment_train.py`:

```python
#!/usr/bin/env python3
"""ResNet training with heavy CPU data augmentation on CIFAR-10."""
import torch, torchvision, time, json, argparse, os
from torchvision import transforms

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--epochs", type=int, default=3)
    p.add_argument("--batch_size", type=int, default=128)
    p.add_argument("--num_workers", type=int, default=8)
    p.add_argument("--output_dir", required=True)
    args = p.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    device = torch.device("cuda")

    # Heavy augmentation pipeline — maximizes CPU work per sample
    transform = transforms.Compose([
        transforms.RandomResizedCrop(32, scale=(0.5, 1.0)),
        transforms.RandomHorizontalFlip(),
        transforms.RandomRotation(15),
        transforms.ColorJitter(brightness=0.4, contrast=0.4, saturation=0.4, hue=0.1),
        transforms.RandomGrayscale(p=0.1),
        transforms.RandomErasing(p=0.3),
        transforms.ToTensor(),
        transforms.Normalize((0.4914, 0.4822, 0.4465), (0.2023, 0.1994, 0.2010)),
        # Extra augmentation: apply random affine and perspective
        transforms.RandomAffine(degrees=10, translate=(0.1, 0.1)),
    ])

    dataset = torchvision.datasets.CIFAR10(
        root=os.path.join(args.output_dir, "data"), train=True,
        download=True, transform=transform)

    loader = torch.utils.data.DataLoader(
        dataset, batch_size=args.batch_size, shuffle=True,
        num_workers=args.num_workers, pin_memory=True, prefetch_factor=4)

    model = torchvision.models.resnet18(num_classes=10).to(device)
    optimizer = torch.optim.SGD(model.parameters(), lr=0.1, momentum=0.9)
    criterion = torch.nn.CrossEntropyLoss()

    print(f"[augment_train] {args.num_workers} workers, batch={args.batch_size}", flush=True)

    for epoch in range(args.epochs):
        model.train()
        t0 = time.perf_counter()
        running_loss = 0.0
        for i, (images, labels) in enumerate(loader):
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()
            outputs = model(images)
            loss = criterion(outputs, labels)
            loss.backward()
            optimizer.step()
            running_loss += loss.item()
            if i % 50 == 0:
                print(f"[augment_train] Epoch {epoch} step {i}/{len(loader)} loss={loss.item():.4f}", flush=True)
        elapsed = time.perf_counter() - t0
        print(f"[augment_train] Epoch {epoch} done in {elapsed:.1f}s, avg_loss={running_loss/len(loader):.4f}", flush=True)

    summary = {"epochs": args.epochs, "batch_size": args.batch_size,
               "num_workers": args.num_workers}
    with open(os.path.join(args.output_dir, "augment_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print("[augment_train] Training complete", flush=True)

if __name__ == "__main__":
    main()
```

### Profiled runs

```bash
AUGMENT_PY="$GAN_VENV/bin/python3"  # or whichever venv has torchvision

# C6 OFF
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$AUGMENT_PY $WORKLOAD/augment_train.py --epochs 3 --batch_size 128 --num_workers 8 --output_dir $RESULTS/e_augment/c6off/aug_output" \
    --output $RESULTS/e_augment/c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# C6 ON
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$AUGMENT_PY $WORKLOAD/augment_train.py --epochs 3 --batch_size 128 --num_workers 8 --output_dir $RESULTS/e_augment/c6on/aug_output" \
    --output $RESULTS/e_augment/c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
```

---

## W6: Stress-ng CPU Load + GPU Workload (Synthetic, isolates thermal coupling)

**Why this workload:** Run a controlled CPU load alongside a GPU workload to directly measure how CPU activity level affects GPU thermal headroom. This is a synthetic control experiment — it lets us dial CPU power consumption independently of the GPU workload.

### Run (no new scripts needed)

```bash
# Run DLRM inference WITH a controlled CPU stress load on socket-1
# This directly tests thermal coupling: socket-1 heat affects socket-0 GPU

# C6 ON, no CPU stress (baseline — same as existing DLRM C6-on)
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_dlrm_stress/no_stress/dlrm_output --warmup 200" \
    --output $RESULTS/e_dlrm_stress/no_stress \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# C6 ON, medium CPU stress (4 cores on socket-1)
# Start stress-ng in background, run DLRM, then kill stress
stress-ng --cpu 4 --taskset 10-13 --timeout 120 &
STRESS_PID=$!
sleep 2
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_dlrm_stress/medium_stress/dlrm_output --warmup 200" \
    --output $RESULTS/e_dlrm_stress/medium_stress \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $STRESS_PID 2>/dev/null

# C6 ON, heavy CPU stress (all socket-1 cores)
stress-ng --cpu 10 --taskset 10-19 --timeout 120 &
STRESS_PID=$!
sleep 2
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_dlrm_stress/heavy_stress/dlrm_output --warmup 200" \
    --output $RESULTS/e_dlrm_stress/heavy_stress \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $STRESS_PID 2>/dev/null
```

---

## Part 1 Summary — Workload Checklist

| ID | Workload | Type | GPU? | Runs | Est. Time |
|----|----------|------|------|------|-----------|
| W1 | Memcached high-rate | Key-value serving | No | 2 (C6 off/on) | ~10 min |
| W2 | Redis high-rate | Key-value serving | No | 2 | ~10 min |
| W3 | Whisper streaming | Audio ML inference | Yes | 2 | ~15 min |
| W4 | YOLO video inference | Vision ML inference | Yes | 2 | ~15 min |
| W5 | Heavy augmentation training | Vision ML training | Yes | 2 | ~20 min |
| W6 | DLRM + CPU stress | Synthetic thermal | Yes | 3 | ~15 min |

**Total:** ~13 runs, ~85 minutes of experiment time.

---

# PART 2: CONTRIBUTION 2 — P-STATE × C-STATE JOINT OPTIMIZATION

**Hypothesis:** For GPU-attached workloads, the "race-to-idle" strategy (max CPU frequency during brief active periods → finish faster → enter C6 sooner → more thermal headroom for GPU) produces better system EDP than the default frequency scaling. Current Linux has no joint P-state + C-state optimization.

**What we're measuring:** System Energy-Delay Product (EDP) under different (frequency governor, C-state) combinations.

---

## 2.1 Understand Current Frequency Governor State

Before any experiments, check the current state:

```bash
# What frequency governor is active?
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor

# What governors are available?
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors

# Current frequency range
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq
cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_min_freq
cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq

# Is intel_pstate active?
cat /sys/devices/system/cpu/intel_pstate/status 2>/dev/null || echo "no intel_pstate sysfs"
ls /sys/devices/system/cpu/cpufreq/ 2>/dev/null
```

**Important:** On Intel systems with `intel_pstate` driver, only `powersave` and `performance` governors are available (not `schedutil`, `ondemand`, etc.). If `intel_pstate` is in `active` mode, these two are the only options. If it's in `passive` mode, generic governors like `schedutil` become available.

To check and switch:
```bash
# Check intel_pstate mode
cat /sys/devices/system/cpu/intel_pstate/status
# If "active": only powersave/performance available
# To switch to passive (enables schedutil):
echo passive | sudo tee /sys/devices/system/cpu/intel_pstate/status
# WARNING: this may not be reversible without reboot on some kernels
```

---

## 2.2 Frequency Governor Helper Functions

```bash
set_freq_governor() {
    local gov="$1"
    echo "[freq] Setting frequency governor to: $gov"
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
        echo "$gov" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
    echo "[freq] Verify: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)"
}

# To explicitly pin frequency (if intel_pstate in active mode):
set_max_freq() {
    local freq_khz="$1"  # e.g., 3000000 for 3.0GHz
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_max_freq; do
        echo "$freq_khz" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_min_freq; do
        echo "$freq_khz" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
}

set_min_freq() {
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_min_freq; do
        echo "800000" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_max_freq; do
        echo "800000" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
}

reset_freq() {
    # Restore default range
    local min_hw=$(cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_min_freq)
    local max_hw=$(cat /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq)
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_min_freq; do
        echo "$min_hw" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
    for cpu in /sys/devices/system/cpu/cpu*/cpufreq/scaling_max_freq; do
        echo "$max_hw" | sudo tee "$cpu" > /dev/null 2>&1 || true
    done
}
```

---

## 2.3 Experiment Matrix

**3 frequency conditions × 2 C-state conditions × 2 workloads = 12 runs**

| Condition | Freq Governor | C6 | Label |
|-----------|--------------|-----|-------|
| 1 | `powersave` (min freq) | OFF | `powersave_c6off` |
| 2 | `powersave` (min freq) | ON | `powersave_c6on` |
| 3 | default (`intel_pstate powersave` = dynamic) | OFF | `default_c6off` |
| 4 | default (`intel_pstate powersave` = dynamic) | ON | `default_c6on` |
| 5 | `performance` (max freq) | OFF | `performance_c6off` |
| 6 | `performance` (max freq) | ON | `performance_c6on` |

**NOTE on intel_pstate:** On this system, `intel_pstate` with `powersave` governor is NOT minimum frequency — it's a dynamic governor that scales with load (similar to `schedutil`). The `performance` governor locks to max frequency. To test actual minimum frequency:
- Set governor to `powersave`
- Then manually pin `scaling_max_freq` to the minimum value

### Workload 1: DLRM batch=1 (strongest thermal coupling signal)

```bash
DLRM_PY="$GAN_VENV/bin/python3"
DLRM_SCRIPT="$WORKLOAD/dlrm_inference.py"
DLRM_ARGS="--batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200"

# --- Condition 1: Minimum frequency + C6 OFF ---
set_freq_governor "powersave"
set_min_freq
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/minfreq_c6off/dlrm_output" \
    --output $RESULTS/e_pstate_dlrm/minfreq_c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# --- Condition 2: Minimum frequency + C6 ON ---
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/minfreq_c6on/dlrm_output" \
    --output $RESULTS/e_pstate_dlrm/minfreq_c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# --- Condition 3: Default (dynamic) + C6 OFF ---
reset_freq
set_freq_governor "powersave"  # intel_pstate dynamic mode
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/default_c6off/dlrm_output" \
    --output $RESULTS/e_pstate_dlrm/default_c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# --- Condition 4: Default (dynamic) + C6 ON ---
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/default_c6on/dlrm_output" \
    --output $RESULTS/e_pstate_dlrm/default_c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# --- Condition 5: Max frequency + C6 OFF ---
set_freq_governor "performance"
for i in $(seq 0 39); do echo 1 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/maxfreq_c6off/dlrm_output" \
    --output $RESULTS/e_pstate_dlrm/maxfreq_c6off \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# --- Condition 6: Max frequency + C6 ON (RACE-TO-IDLE) ---
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_PY $DLRM_SCRIPT $DLRM_ARGS --output_dir $RESULTS/e_pstate_dlrm/maxfreq_c6on/dlrm_output" \
    --output $RESULTS/e_pstate_dlrm/maxfreq_c6on \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

# --- RESET to default ---
reset_freq
set_freq_governor "powersave"
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
```

### Workload 2: RL Training (GRPO)

Same 6 conditions, replacing DLRM command with RL command:

```bash
RL_PY="$PRADYUT/rl_venv/bin/python"
RL_SCRIPT="$PRADYUT/workload/rl_train.py"
RL_ARGS="--steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir"

# Repeat all 6 conditions with:
# --cmd "$RL_PY $RL_SCRIPT $RL_ARGS $RESULTS/e_pstate_rl/CONDITION/rl_output"
# --output $RESULTS/e_pstate_rl/CONDITION

# Conditions: minfreq_c6off, minfreq_c6on, default_c6off, default_c6on, maxfreq_c6off, maxfreq_c6on
# Follow the exact same pattern as DLRM above, substituting the command.
```

---

## 2.4 Analysis: Compute System EDP

After all runs complete, compute System EDP for each condition.

Write this to `$WORKLOAD/compute_edp.py`:

```python
#!/usr/bin/env python3
"""Compute System EDP for P-state x C-state experiment matrix."""
import csv, json, os, sys

def parse_rapl(path):
    vals = {"pkg0": [], "pkg1": []}
    with open(path) as f:
        for row in csv.DictReader(f):
            for k, v in row.items():
                try:
                    val = float(v)
                    if "package-0" in k and "dram" not in k: vals["pkg0"].append(val)
                    elif "package-1" in k and "dram" not in k: vals["pkg1"].append(val)
                except: pass
    pkg0 = sum(vals["pkg0"])/len(vals["pkg0"]) if vals["pkg0"] else 0
    pkg1 = sum(vals["pkg1"])/len(vals["pkg1"]) if vals["pkg1"] else 0
    return pkg0 + pkg1

def parse_gpu_power(path):
    vals = []
    with open(path) as f:
        for row in csv.DictReader(f):
            try: vals.append(float(row.get("gpu0_power_W","0").strip()))
            except: pass
    return sum(vals)/len(vals) if vals else 0

def parse_duration(path):
    with open(path) as f:
        d = json.load(f)
    return d.get("train_duration_s", 0)

def parse_dlrm_throughput(path):
    if not os.path.exists(path): return None
    with open(path) as f:
        d = json.load(f)
    return d.get("throughput_qps", None)

results_dir = sys.argv[1] if len(sys.argv) > 1 else "/users/sorendu/pradyut/experiments/results/e_pstate_dlrm"

print(f"{'Condition':<25} {'CPU_W':>7} {'GPU_W':>7} {'Time_s':>8} {'CPU_E_J':>9} {'GPU_E_J':>9} {'Sys_E_J':>9} {'Sys_EDP':>12} {'QPS':>8}")
print("-" * 100)

for cond in sorted(os.listdir(results_dir)):
    d = os.path.join(results_dir, cond)
    if not os.path.isdir(d): continue
    try:
        cpu_w = parse_rapl(os.path.join(d, "rapl_trace.csv"))
        gpu_w = parse_gpu_power(os.path.join(d, "gpu_trace.csv"))
        time_s = parse_duration(os.path.join(d, "run_metadata.json"))
        cpu_e = cpu_w * time_s
        gpu_e = gpu_w * time_s
        sys_e = cpu_e + gpu_e
        sys_edp = sys_e * time_s

        qps = parse_dlrm_throughput(os.path.join(d, "dlrm_output", "dlrm_summary.json"))
        qps_str = f"{qps:.1f}" if qps else "N/A"

        print(f"{cond:<25} {cpu_w:>7.1f} {gpu_w:>7.1f} {time_s:>8.1f} {cpu_e:>9.0f} {gpu_e:>9.0f} {sys_e:>9.0f} {sys_edp:>12.0f} {qps_str:>8}")
    except Exception as e:
        print(f"{cond:<25} ERROR: {e}")
```

Run it:
```bash
python3 $WORKLOAD/compute_edp.py $RESULTS/e_pstate_dlrm
python3 $WORKLOAD/compute_edp.py $RESULTS/e_pstate_rl
```

### What to look for
- **Best system EDP** should be `maxfreq_c6on` (race-to-idle + deep sleep)
- **Worst system EDP** should be `minfreq_c6off` (slow CPU + shallow sleep + thermal pressure)
- **Default** (`default_c6on`) should be in between — this is the gap the joint governor can close
- If `maxfreq_c6on` beats `default_c6on`, that proves the joint P-state+C-state optimization is valuable
- Record the actual CPU frequency during runs from `cpu_frequency_events.csv` (if captured by ftrace) or from turbostat

### Additional measurement: turbostat during runs

Run turbostat in parallel with the profiler to capture actual CPU frequencies:

```bash
# In a separate terminal, run during each experiment:
sudo turbostat --show Core,CPU,Avg_MHz,Busy%,Bzy_MHz,PkgWatt,CoreTmp \
    --interval 1 --num_iterations 120 \
    2>/dev/null | tee $RESULTS/e_pstate_dlrm/CONDITION/turbostat.log
```

---

# PART 3: CONTRIBUTION 3 — PACKAGE C-STATE COORDINATION

**Hypothesis:** Per-core governors leave package C-state (PC6) residency on the table because they don't coordinate. For GPU workloads where most CPU work is dispatch (1-3 cores needed), consolidating work onto fewer cores and steering interrupts can increase PC6 residency, reducing socket-level power and freeing thermal headroom for the GPU.

---

## 3.1 Step 1: Measure Current Package C-State Residency (Baseline)

First, measure how much time the package currently spends in PC6 during existing workloads. This requires turbostat.

```bash
# Check turbostat is available
which turbostat || echo "Need to install: sudo apt-get install linux-tools-$(uname -r)"

# Verify it shows package C-states
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --num_iterations 3 --interval 2
# If Pkg%pc6 column appears, package C-state monitoring is supported
```

### Run turbostat alongside existing DLRM and RL workloads

```bash
# Terminal 1: Start turbostat logging
sudo turbostat --show Core,CPU,Avg_MHz,Busy%,Bzy_MHz,PkgWatt,Pkg%pc2,Pkg%pc6,CoreTmp \
    --interval 2 --num_iterations 300 \
    2>/dev/null > $RESULTS/e_pkgc6_baseline/dlrm_c6on_turbostat.log &
TURBO_PID=$!

# Terminal 2: Run DLRM with C6 on (default scheduling)
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --output_dir $RESULTS/e_pkgc6_baseline/dlrm_default/dlrm_output --warmup 200" \
    --output $RESULTS/e_pkgc6_baseline/dlrm_default \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

kill $TURBO_PID 2>/dev/null
```

Repeat for RL training:
```bash
sudo turbostat --show Core,CPU,Avg_MHz,Busy%,Bzy_MHz,PkgWatt,Pkg%pc2,Pkg%pc6,CoreTmp \
    --interval 2 --num_iterations 300 \
    2>/dev/null > $RESULTS/e_pkgc6_baseline/rl_c6on_turbostat.log &
TURBO_PID=$!

sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$PRADYUT/rl_venv/bin/python $PRADYUT/workload/rl_train.py --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64 --output_dir $RESULTS/e_pkgc6_baseline/rl_default/rl_output" \
    --output $RESULTS/e_pkgc6_baseline/rl_default \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

kill $TURBO_PID 2>/dev/null
```

---

## 3.2 Step 2: Interrupt Steering Experiment

Steer all interrupts to a small set of cores. This allows remaining cores to stay in C6, increasing the probability that ALL cores on a socket are simultaneously idle (enabling PC6).

### Find current interrupt distribution

```bash
# See which CPUs handle interrupts
cat /proc/interrupts | head -5
# See IRQ affinity for key interrupts (especially NIC and GPU)
for irq in $(ls /proc/irq/ | grep -E '^[0-9]+$'); do
    aff=$(cat /proc/irq/$irq/smp_affinity_list 2>/dev/null)
    desc=$(cat /proc/irq/$irq/actions 2>/dev/null || grep "^ *$irq:" /proc/interrupts | awk '{print $NF}')
    if [ -n "$aff" ]; then
        echo "IRQ $irq -> CPUs $aff ($desc)"
    fi
done 2>/dev/null | head -30
```

### Set interrupt affinity

```bash
steer_interrupts_to() {
    local cpumask="$1"  # hex mask, e.g., "3" = CPUs 0,1
    echo "[irq] Steering all interrupts to mask=$cpumask"
    # Stop irqbalance first
    sudo systemctl stop irqbalance 2>/dev/null || true
    sudo killall irqbalance 2>/dev/null || true
    for irq in $(ls /proc/irq/ | grep -E '^[0-9]+$'); do
        echo "$cpumask" | sudo tee /proc/irq/$irq/smp_affinity > /dev/null 2>&1 || true
    done
}

restore_interrupts() {
    echo "[irq] Restoring default interrupt distribution"
    sudo systemctl start irqbalance 2>/dev/null || true
}
```

### Consolidation experiment: DLRM with varying core counts

```bash
mkdir -p $RESULTS/e_pkgc6_consolidate

# Ensure C6 is ON for all runs
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done

DLRM_BASE="$GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200"

# --- Config A: Default scheduling (no consolidation, irqbalance active) ---
restore_interrupts
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 120 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate/spread_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/spread/dlrm_output" \
    --output $RESULTS/e_pkgc6_consolidate/spread \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# --- Config B: Pin to 4 cores + steer interrupts (moderate consolidation) ---
steer_interrupts_to "f"  # hex f = CPUs 0,1,2,3
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 120 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate/consolidated_4core_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "taskset -c 0-3 $DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/consolidated_4core/dlrm_output" \
    --output $RESULTS/e_pkgc6_consolidate/consolidated_4core \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# --- Config C: Pin to 2 cores + steer interrupts (aggressive consolidation) ---
steer_interrupts_to "3"  # hex 3 = CPUs 0,1
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 120 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate/consolidated_2core_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "taskset -c 0-1 $DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/consolidated_2core/dlrm_output" \
    --output $RESULTS/e_pkgc6_consolidate/consolidated_2core \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# --- Config D: Pin to 1 core + steer interrupts (maximum consolidation) ---
steer_interrupts_to "1"  # hex 1 = CPU 0 only
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 120 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate/consolidated_1core_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "taskset -c 0 $DLRM_BASE --output_dir $RESULTS/e_pkgc6_consolidate/consolidated_1core/dlrm_output" \
    --output $RESULTS/e_pkgc6_consolidate/consolidated_1core \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# --- RESET ---
restore_interrupts
```

### Repeat for RL training

```bash
RL_CMD_BASE="$PRADYUT/rl_venv/bin/python $PRADYUT/workload/rl_train.py --steps 15 --batch_size 4 --num_generations 4 --max_completion_length 64"

# Same 4 configs: spread, 4-core, 2-core, 1-core
# Use --output_dir $RESULTS/e_pkgc6_consolidate_rl/CONFIG/rl_output
# Wrap with taskset for consolidated configs
# Run turbostat in parallel for each

# Config A: spread (default)
restore_interrupts
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 300 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate_rl/spread_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "$RL_CMD_BASE --output_dir $RESULTS/e_pkgc6_consolidate_rl/spread/rl_output" \
    --output $RESULTS/e_pkgc6_consolidate_rl/spread \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# Config B: 4 cores
steer_interrupts_to "f"
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 300 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate_rl/consolidated_4core_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "taskset -c 0-3 $RL_CMD_BASE --output_dir $RESULTS/e_pkgc6_consolidate_rl/consolidated_4core/rl_output" \
    --output $RESULTS/e_pkgc6_consolidate_rl/consolidated_4core \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# Config C: 2 cores
steer_interrupts_to "3"
sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 300 \
    2>/dev/null > $RESULTS/e_pkgc6_consolidate_rl/consolidated_2core_turbostat.log &
TURBO_PID=$!
sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "taskset -c 0-1 $RL_CMD_BASE --output_dir $RESULTS/e_pkgc6_consolidate_rl/consolidated_2core/rl_output" \
    --output $RESULTS/e_pkgc6_consolidate_rl/consolidated_2core \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle
kill $TURBO_PID 2>/dev/null

# RESET
restore_interrupts
```

---

## 3.3 Step 3: Analyze Package C-State Gap

Write this to `$WORKLOAD/analyze_pkgc6.py`:

```python
#!/usr/bin/env python3
"""Parse turbostat logs to extract Pkg%pc6 time series."""
import sys, re

def parse_turbostat(path):
    """Extract Pkg%pc6 values from turbostat output."""
    pc6_values = []
    pkg_watts = []
    with open(path) as f:
        for line in f:
            cols = line.strip().split()
            if not cols or cols[0] in ("Core", "CPU", "-"):
                continue
            # turbostat format varies; look for numeric lines
            # Find the Pkg%pc6 column by header
            # This is a simplified parser — adjust column indices based on actual output
            try:
                for i, val in enumerate(cols):
                    if "." in val:
                        fval = float(val)
            except:
                continue
    # Better approach: just read the header and map columns
    headers = None
    pc6_col = None
    watt_col = None
    with open(path) as f:
        for line in f:
            cols = line.strip().split()
            if not cols:
                continue
            if "Pkg%pc6" in cols:
                headers = cols
                pc6_col = cols.index("Pkg%pc6")
                watt_col = cols.index("PkgWatt") if "PkgWatt" in cols else None
                continue
            if headers and pc6_col is not None:
                try:
                    pc6_values.append(float(cols[pc6_col]))
                    if watt_col:
                        pkg_watts.append(float(cols[watt_col]))
                except:
                    pass

    if pc6_values:
        avg_pc6 = sum(pc6_values) / len(pc6_values)
        print(f"  Pkg%pc6: mean={avg_pc6:.1f}%, min={min(pc6_values):.1f}%, max={max(pc6_values):.1f}%")
        print(f"  Samples: {len(pc6_values)}")
    if pkg_watts:
        avg_w = sum(pkg_watts) / len(pkg_watts)
        print(f"  PkgWatt: mean={avg_w:.1f}W")
    return pc6_values, pkg_watts

if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(f"\n=== {path} ===")
        parse_turbostat(path)
```

Run:
```bash
python3 $WORKLOAD/analyze_pkgc6.py $RESULTS/e_pkgc6_consolidate/*_turbostat.log
```

### What to look for
- **Spread (default):** Pkg%pc6 should be moderate. Work spread across cores means not all cores idle simultaneously.
- **Consolidated 2-core:** Pkg%pc6 should be higher. Only 2 cores doing work, 8 others idle → higher chance of package-level deep sleep.
- **Consolidated 1-core:** Pkg%pc6 should be highest. But performance might suffer if the single core is a bottleneck.
- **Key metric:** Does the Pkg%pc6 increase translate to lower PkgWatt? Does lower PkgWatt translate to better GPU performance?
- **The tradeoff:** At what consolidation level does performance degrade? That's the operating point the coordinator governor would dynamically choose.

---

## 3.4 Step 4: Combined Experiment (Contribution 2 + 3)

The ultimate test: consolidation + race-to-idle + C6 on.

```bash
# Best combined configuration:
steer_interrupts_to "3"  # CPUs 0,1
set_freq_governor "performance"  # max frequency on active cores
for i in $(seq 0 39); do echo 0 | sudo tee /sys/devices/system/cpu/cpu${i}/cpuidle/state3/disable > /dev/null; done

sudo turbostat --show Pkg%pc2,Pkg%pc6,PkgWatt --interval 2 --num_iterations 120 \
    2>/dev/null > $RESULTS/e_combined_best/turbostat.log &
TURBO_PID=$!

sudo python3 $TOOLKIT/profile_orchestrator.py \
    --cmd "taskset -c 0-1 $GAN_VENV/bin/python3 $WORKLOAD/dlrm_inference.py --batch_size 1 --num_queries 10000 --num_tables 26 --table_size 100000 --embedding_dim 128 --warmup 200 --output_dir $RESULTS/e_combined_best/dlrm_output" \
    --output $RESULTS/e_combined_best \
    --rapl_interval_ms 500 --gpu_interval_ms 500 --cstate_interval_ms 500 \
    --cpuidle_snapshot --msr_snapshot --trace_idle

kill $TURBO_PID 2>/dev/null

# RESET everything
restore_interrupts
reset_freq
set_freq_governor "powersave"
```

Compare this against the original DLRM C6-off default result (223 QPS, 57W CPU, 44.8s).

---

# PART 4: ANALYSIS SCRIPTS AND RESULT EXTRACTION

## 4.1 Master Summary Script

Write this to `$WORKLOAD/master_summary.py`:

```python
#!/usr/bin/env python3
"""
Master summary across all experiments.
Produces a single table with: workload, condition, C6%, CPU power, GPU power,
performance metric, System EDP.
"""
import csv, json, os, sys, statistics

def safe_mean(vals):
    return round(statistics.mean(vals), 2) if vals else 0

def parse_idle(path):
    counts = {}
    total = 0
    try:
        with open(path) as f:
            for row in csv.DictReader(f):
                name = row.get("state_name", "?")
                counts[name] = counts.get(name, 0) + 1
                total += 1
    except: pass
    c6_pct = round(counts.get("C6", 0) / total * 100, 1) if total else 0
    return total, c6_pct

def parse_rapl(path):
    vals = []
    try:
        with open(path) as f:
            for row in csv.DictReader(f):
                pkg = 0
                for k, v in row.items():
                    if "package" in k and "dram" not in k:
                        try: pkg += float(v)
                        except: pass
                if pkg > 0: vals.append(pkg)
    except: pass
    return safe_mean(vals)

def parse_gpu(path):
    power, util = [], []
    try:
        with open(path) as f:
            for row in csv.DictReader(f):
                try: power.append(float(row.get("gpu0_power_W","0").strip()))
                except: pass
                try: util.append(float(row.get("gpu0_util_pct","0").strip()))
                except: pass
    except: pass
    return safe_mean(power), safe_mean(util)

def parse_meta(path):
    try:
        with open(path) as f: return json.load(f).get("train_duration_s", 0)
    except: return 0

results_base = sys.argv[1] if len(sys.argv) > 1 else "/users/sorendu/pradyut/experiments/results"

print(f"{'Experiment':<35} {'Cond':<20} {'Events':>8} {'C6%':>6} {'CPU_W':>7} {'GPU_W':>7} {'GPU%':>6} {'Time_s':>8} {'Sys_EDP':>12}")
print("=" * 120)

for exp_dir in sorted(os.listdir(results_base)):
    exp_path = os.path.join(results_base, exp_dir)
    if not os.path.isdir(exp_path): continue
    for cond in sorted(os.listdir(exp_path)):
        cond_path = os.path.join(exp_path, cond)
        if not os.path.isdir(cond_path): continue
        # Skip non-result dirs
        if not os.path.exists(os.path.join(cond_path, "rapl_trace.csv")): continue

        total, c6_pct = parse_idle(os.path.join(cond_path, "idle_events.csv"))
        cpu_w = parse_rapl(os.path.join(cond_path, "rapl_trace.csv"))
        gpu_w, gpu_util = parse_gpu(os.path.join(cond_path, "gpu_trace.csv"))
        time_s = parse_meta(os.path.join(cond_path, "run_metadata.json"))
        sys_e = (cpu_w + gpu_w) * time_s
        sys_edp = sys_e * time_s if time_s > 0 else 0

        print(f"{exp_dir:<35} {cond:<20} {total:>8} {c6_pct:>5.1f}% {cpu_w:>7.1f} {gpu_w:>7.1f} {gpu_util:>5.1f}% {time_s:>8.1f} {sys_edp:>12.0f}")
```

Run:
```bash
python3 $WORKLOAD/master_summary.py $RESULTS
```

---

## 4.2 Per-Core Idle Timeline Reconstruction (for Package C-state analysis)

Write this to `$WORKLOAD/core_idle_timeline.py`:

```python
#!/usr/bin/env python3
"""
Reconstruct per-core idle timelines from idle_events.csv.
Compute: what fraction of time were ALL socket-0 cores idle simultaneously?
This is the theoretical maximum Pkg%pc6.
"""
import csv, sys, numpy as np

SOCKET0_CORES = list(range(0, 10)) + list(range(20, 30))

def analyze(path):
    events = []
    with open(path) as f:
        for row in csv.DictReader(f):
            if row.get("event") != "idle_complete": continue
            cpu = int(row["cpu"])
            ts = float(row["timestamp_s"])
            dur_s = float(row["duration_us"]) / 1e6
            if cpu in SOCKET0_CORES:
                events.append((ts - dur_s, ts, cpu))  # (idle_start, idle_end, cpu)

    if not events:
        print("No socket-0 idle events found")
        return

    t_min = min(e[0] for e in events)
    t_max = max(e[1] for e in events)
    duration = t_max - t_min

    # Discretize into 100µs bins
    bin_us = 100
    n_bins = int((duration * 1e6) / bin_us) + 1
    core_idle = np.zeros((len(SOCKET0_CORES), n_bins), dtype=bool)

    core_idx = {c: i for i, c in enumerate(SOCKET0_CORES)}
    for idle_start, idle_end, cpu in events:
        ci = core_idx.get(cpu)
        if ci is None: continue
        b_start = int((idle_start - t_min) * 1e6 / bin_us)
        b_end = int((idle_end - t_min) * 1e6 / bin_us)
        b_start = max(0, b_start)
        b_end = min(n_bins, b_end)
        core_idle[ci, b_start:b_end] = True

    all_idle = np.all(core_idle, axis=0)
    pct_all_idle = np.mean(all_idle) * 100

    per_core_pct = [np.mean(core_idle[i]) * 100 for i in range(len(SOCKET0_CORES))]
    avg_per_core = np.mean(per_core_pct)

    print(f"Duration: {duration:.1f}s, Bins: {n_bins}")
    print(f"Avg per-core idle%: {avg_per_core:.1f}%")
    print(f"ALL cores idle simultaneously: {pct_all_idle:.1f}% (theoretical max Pkg%pc6)")
    print(f"Gap (per-core avg - all-core): {avg_per_core - pct_all_idle:.1f} percentage points")

if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(f"\n=== {path} ===")
        analyze(path)
```

Run on existing data:
```bash
python3 $WORKLOAD/core_idle_timeline.py \
    $RESULTS/e_dlrm_batch1/c6on/idle_events.csv \
    $RESULTS/e_pkgc6_consolidate/spread/idle_events.csv \
    $RESULTS/e_pkgc6_consolidate/consolidated_2core/idle_events.csv
```

---

# EXECUTION ORDER AND TIMELINE

| Priority | Experiment | Runs | Est. Time | Purpose |
|----------|-----------|------|-----------|---------|
| **1** | Part 2: P-state × C-state on DLRM | 6 | ~30 min | Core contribution 2 data |
| **2** | Part 2: P-state × C-state on RL | 6 | ~60 min | Second workload for contribution 2 |
| **3** | Part 3: Package consolidation on DLRM | 4 + turbostat | ~30 min | Core contribution 3 data |
| **4** | Part 3: Package consolidation on RL | 3 + turbostat | ~45 min | Second workload for contribution 3 |
| **5** | Part 3: Combined best config | 1 | ~5 min | Combined contributions 2+3 |
| **6** | Part 1: W1 Memcached | 2 | ~10 min | Non-ML C6 check |
| **7** | Part 1: W2 Redis | 2 | ~10 min | Non-ML C6 check |
| **8** | Part 1: W3 Whisper | 2 | ~15 min | ML inference C6 check |
| **9** | Part 1: W4 YOLO | 2 | ~15 min | Vision inference C6 check |
| **10** | Part 1: W5 Augmentation training | 2 | ~20 min | CPU-heavy ML C6 check |
| **11** | Part 1: W6 Stress-ng + DLRM | 3 | ~15 min | Thermal coupling control |
| **12** | Run analysis scripts | — | ~10 min | Extract all results |

**Total: ~42 runs, ~4-5 hours**

---

# GOTCHAS AND REMINDERS

1. **Always check disk** before starting: `df -h /`. Delete `ftrace_trace.dat` and `ftrace_report.txt` after each run if they exist.
2. **Always reset state** after experiments: restore C6, restore frequency governor, restore interrupt affinity.
3. **turbostat must run as root** and should be started BEFORE the profiler, killed AFTER.
4. **intel_pstate governor names** can be confusing: `powersave` under intel_pstate is NOT minimum frequency — it's dynamic scaling. To force minimum frequency, set both `scaling_min_freq` and `scaling_max_freq` to the minimum value.
5. **Frequency changes affect ALL cores** — there's no per-core frequency control on this platform with intel_pstate.
6. **Interrupt steering** may break things if you redirect GPU interrupts away from socket-0. Be careful with the affinity mask — make sure it includes at least one socket-0 core.
7. **ftrace sampler cleanup** can hang. If the profiler doesn't finish within 5 minutes after the workload completes, check for orphan trace-cmd processes: `sudo pgrep -f trace-cmd` and kill them.
8. **Write new workload scripts** (whisper_streaming.py, yolo_inference.py, augment_train.py, compute_edp.py, master_summary.py, analyze_pkgc6.py, core_idle_timeline.py) to the `$WORKLOAD` directory BEFORE running experiments.
