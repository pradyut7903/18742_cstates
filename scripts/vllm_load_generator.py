#!/usr/bin/env python3
"""
vLLM Poisson load generator.
Sends requests at a specified rate with random prompt/output lengths.
Records per-request timing to a JSONL file.
"""
import argparse, time, json, random, threading, requests, numpy as np, sys

def generate_prompt(length):
    words = ["the","quick","brown","fox","jumps","over","lazy","dog","and","a",
             "large","model","processes","text","efficiently","with","deep","learning"]
    return " ".join(random.choices(words, k=length))

def send_request(server, prompt, max_tokens, result_list, idx, arrival):
    send_time = time.perf_counter()
    first_token_time = None
    completion_time  = None
    num_output = 0
    success = True
    error = None
    try:
        resp = requests.post(
            f"{server}/v1/completions",
            json={"model": "default", "prompt": prompt, "max_tokens": max_tokens,
                  "temperature": 0.0, "stream": False},
            timeout=120
        )
        completion_time = time.perf_counter() - arrival
        if resp.status_code == 200:
            data = resp.json()
            num_output = data.get("usage", {}).get("completion_tokens", 0)
            first_token_time = completion_time  # no streaming, use completion
        else:
            success = False
            error = f"HTTP {resp.status_code}"
    except Exception as e:
        completion_time = time.perf_counter() - arrival
        success = False
        error = str(e)

    result_list.append({
        "request_id": idx,
        "prompt_len": len(prompt.split()),
        "max_tokens": max_tokens,
        "arrival_time": arrival,
        "send_time": send_time - arrival,
        "first_token_time": first_token_time,
        "completion_time": completion_time,
        "num_output_tokens": num_output,
        "success": success,
        "error": error
    })

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--server", default="http://localhost:8000")
    p.add_argument("--rate", type=float, default=2.0, help="req/s (Poisson)")
    p.add_argument("--duration", type=int, default=180, help="seconds")
    p.add_argument("--prompt-len-min", type=int, default=32)
    p.add_argument("--prompt-len-max", type=int, default=512)
    p.add_argument("--max-tokens-min", type=int, default=64)
    p.add_argument("--max-tokens-max", type=int, default=256)
    p.add_argument("--output", required=True)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--trace", default=None, help="Path to BurstGPT inter-arrival CSV (overrides --rate)")
    args = p.parse_args()

    np.random.seed(args.seed)
    random.seed(args.seed)

    results = []
    threads = []
    t0 = time.perf_counter()

    if args.trace:
        # BurstGPT replay mode: read inter-arrival times from CSV column
        import csv as csvmod
        arrivals = []
        with open(args.trace) as f:
            reader = csvmod.DictReader(f)
            t_acc = 0.0
            for row in reader:
                # Try to find inter-arrival column
                for col in ["inter_arrival_s", "iat_s", "inter_arrival", "iat"]:
                    if col in row:
                        t_acc += float(row[col])
                        arrivals.append(t_acc)
                        break
                if t_acc > args.duration:
                    break
        print(f"[generator] BurstGPT replay: {len(arrivals)} arrivals over {t_acc:.1f}s", flush=True)
        schedule = arrivals
    else:
        # Poisson arrivals
        intervals = np.random.exponential(1.0 / args.rate, size=int(args.rate * args.duration * 2))
        schedule = list(np.cumsum(intervals))
        schedule = [t for t in schedule if t <= args.duration]
        print(f"[generator] Poisson rate={args.rate} req/s, {len(schedule)} requests over {args.duration}s", flush=True)

    for idx, arr_t in enumerate(schedule):
        now = time.perf_counter() - t0
        wait = arr_t - now
        if wait > 0:
            time.sleep(wait)
        prompt_len = random.randint(args.prompt_len_min, args.prompt_len_max)
        max_tok    = random.randint(args.max_tokens_min, args.max_tokens_max)
        prompt     = generate_prompt(prompt_len)
        t = threading.Thread(
            target=send_request,
            args=(args.server, prompt, max_tok, results, idx, time.perf_counter() - t0),
            daemon=True
        )
        t.start()
        threads.append(t)
        if idx % 50 == 0:
            print(f"[generator] Sent {idx}/{len(schedule)} requests", flush=True)

    for t in threads:
        t.join(timeout=130)

    with open(args.output, "w") as f:
        for r in sorted(results, key=lambda x: x["request_id"]):
            f.write(json.dumps(r) + "\n")

    successes = sum(1 for r in results if r["success"])
    print(f"[generator] Done. {successes}/{len(results)} successful.", flush=True)

if __name__ == "__main__":
    main()
