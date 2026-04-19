#!/usr/bin/env python3
"""
GRPO-style RL stand-in for C-state profiling when full TRL/GRPO stack is unavailable.
Produces sustained GPU+CPU load with similar CLI to the paper experiments.
"""
import argparse
import json
import os
import time

import torch


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--steps", type=int, default=15)
    p.add_argument("--batch_size", type=int, default=4)
    p.add_argument("--num_generations", type=int, default=4)
    p.add_argument("--max_completion_length", type=int, default=64)
    p.add_argument("--output_dir", required=True)
    args = p.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    # Small MLP "policy" — enough work to stress dispatch + GPU
    d = min(512, args.max_completion_length * 8)
    model = torch.nn.Sequential(
        torch.nn.Linear(d, 256),
        torch.nn.ReLU(),
        torch.nn.Linear(256, 128),
        torch.nn.ReLU(),
        torch.nn.Linear(128, 32),
    ).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4)

    total_iters = args.steps * args.batch_size * args.num_generations
    x = torch.randn(args.batch_size, d, device=device)
    tgt = torch.randint(0, 32, (args.batch_size,), device=device)

    t0 = time.perf_counter()
    for i in range(total_iters):
        opt.zero_grad(set_to_none=True)
        logits = model(x)
        loss = torch.nn.functional.cross_entropy(logits, tgt)
        loss.backward()
        opt.step()
        if i % max(1, total_iters // 10) == 0:
            print(f"[rl_train] step {i}/{total_iters} loss={loss.item():.4f}", flush=True)
    torch.cuda.synchronize() if device.type == "cuda" else None
    elapsed = time.perf_counter() - t0

    summary = {
        "mode": "synthetic_grpo_stand_in",
        "steps": args.steps,
        "batch_size": args.batch_size,
        "num_generations": args.num_generations,
        "total_optimizer_steps": total_iters,
        "elapsed_s": round(elapsed, 3),
        "device": str(device),
    }
    with open(os.path.join(args.output_dir, "rl_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(f"[rl_train] Done in {elapsed:.1f}s", flush=True)


if __name__ == "__main__":
    main()
