#!/usr/bin/env python3
import os

base = "/sys/devices/system/cpu/cpu0/cpuidle"
for s in sorted(os.listdir(base)):
    try:
        name = open(f"{base}/{s}/name").read().strip()
        disable = open(f"{base}/{s}/disable").read().strip()
        lat = open(f"{base}/{s}/latency").read().strip()
        res = open(f"{base}/{s}/residency").read().strip()
        print(f"{s}: name={name}  disable={disable}  latency={lat}us  residency={res}us")
    except Exception as e:
        print(f"{s}: error {e}")
