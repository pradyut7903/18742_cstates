#!/usr/bin/env python3
"""Parse turbostat logs to extract Pkg%pc6 time series."""
import sys


def parse_turbostat(path):
    pc6_values = []
    pkg_watts = []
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
                    if watt_col is not None:
                        pkg_watts.append(float(cols[watt_col]))
                except (IndexError, ValueError):
                    pass

    if pc6_values:
        avg_pc6 = sum(pc6_values) / len(pc6_values)
        print(
            f"  Pkg%pc6: mean={avg_pc6:.1f}%, min={min(pc6_values):.1f}%, max={max(pc6_values):.1f}%"
        )
        print(f"  Samples: {len(pc6_values)}")
    if pkg_watts:
        avg_w = sum(pkg_watts) / len(pkg_watts)
        print(f"  PkgWatt: mean={avg_w:.1f}W")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(f"\n=== {path} ===")
        parse_turbostat(path)
