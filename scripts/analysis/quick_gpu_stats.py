import csv, collections, statistics

path = r"c:\Users\Prodyut\Downloads\cstates_master\R00_gpu_trace.csv"

# Load data for GPU 0 only
rows = []
with open(path) as f:
    reader = csv.DictReader(f)
    for row in reader:
        row = {k.strip(): v.strip() for k, v in row.items()}
        if row.get('index') == '0':
            try:
                util = int(row['utilization.gpu [%]'].replace('%', '').strip())
                freq = int(row['clocks.current.sm [MHz]'].replace('MHz', '').strip())
                pwr = float(row['power.draw [W]'].replace('W', '').strip())
                mem = float(row['memory.used [MiB]'].replace('MiB', '').strip())
                rows.append((util, freq, pwr, mem))
            except:
                pass

utils = [r[0] for r in rows]
freqs = [r[1] for r in rows]
pwrs  = [r[2] for r in rows]
mems  = [r[3] for r in rows]

print(f"Total samples (GPU 0): {len(rows)}")
print(f"\nGPU Utilization distribution:")
for thresh in [0, 1, 5, 10, 20, 50]:
    count = sum(1 for u in utils if u <= thresh)
    print(f"  <= {thresh:3d}%: {count:4d} samples ({100*count/len(utils):.1f}%)")
print(f"  Mean: {statistics.mean(utils):.1f}%  Peak: {max(utils)}%")

print(f"\nSM Clock Frequency:")
print(f"  At 135 MHz (idle): {sum(1 for f in freqs if f == 135)} samples ({100*sum(1 for f in freqs if f == 135)/len(freqs):.1f}%)")
print(f"  At 1312 MHz (max): {sum(1 for f in freqs if f >= 1300)} samples ({100*sum(1 for f in freqs if f >= 1300)/len(freqs):.1f}%)")
print(f"  Unique values: {sorted(set(freqs))}")

print(f"\nGPU Power:")
print(f"  Min: {min(pwrs):.1f} W  Max: {max(pwrs):.1f} W  Mean: {statistics.mean(pwrs):.1f} W")

print(f"\nGPU Memory:")
print(f"  Peak: {max(mems):.0f} MiB ({100*max(mems)/16384:.1f}% of 16 GB)")
print(f"  Available headroom: {16384-max(mems):.0f} MiB ({100*(16384-max(mems))/16384:.1f}%)")
print(f"\n=> Can increase batch by ~{int((16384-max(mems))/max(mems))}x before hitting OOM")
print(f"=> E.g. batch_size 4->32 or 4->48 should fit (rough estimate)")
