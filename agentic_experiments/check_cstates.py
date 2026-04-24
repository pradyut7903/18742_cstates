#!/usr/bin/env python3
"""Check current C-state enable/disable status."""
import os

base = "/sys/devices/system/cpu"
cpus = sorted([d for d in os.listdir(base) if d.startswith("cpu") and d[3:].isdigit()],
              key=lambda x: int(x[3:]))

print(f"{'CPU':<8} {'State':<8} {'Name':<12} {'Disabled'}")
print("-" * 40)
for cpu in cpus[:8]:  # Show first 8 CPUs
    idle_dir = os.path.join(base, cpu, "cpuidle")
    if not os.path.isdir(idle_dir):
        continue
    for state in sorted(os.listdir(idle_dir)):
        sp = os.path.join(idle_dir, state)
        try:
            name = open(os.path.join(sp, "name")).read().strip()
            dis  = open(os.path.join(sp, "disable")).read().strip()
            print(f"{cpu:<8} {state:<8} {name:<12} {dis}")
        except Exception:
            pass
    break  # Just show first CPU in detail

# Summary for all CPUs
print("\nC6 summary:")

def find_c6_state(cpu_dir):
    idle_dir = os.path.join(base, cpu_dir, "cpuidle")
    if not os.path.isdir(idle_dir):
        return None
    for state in sorted(os.listdir(idle_dir)):
        name_path = os.path.join(idle_dir, state, "name")
        if os.path.exists(name_path) and open(name_path).read().strip() == "C6":
            return state
    return None

c6_enabled = 0
c6_disabled = 0
c6_state_name = None
for cpu in cpus:
    state_name = find_c6_state(cpu)
    if state_name is None:
        continue
    c6_state_name = state_name
    c6_dis = os.path.join(base, cpu, "cpuidle", state_name, "disable")
    val = open(c6_dis).read().strip()
    if val == "0":
        c6_enabled += 1
    else:
        c6_disabled += 1

if c6_state_name:
    print(f"  C6 state path: {c6_state_name}")
print(f"  C6 enabled:  {c6_enabled} cores")
print(f"  C6 disabled: {c6_disabled} cores")
