#!/usr/bin/env python3
"""Analyze the Sqrt perfect-squares and ArcTan2 boundary dumps.

ArcTan2 reference model = axis special cases + octant dispatch + BIOS Div
(truncate toward zero) + bit-exact ArcTan model. The octant comparison
operators are the unknowns the boundary sweep pins down.
"""
import csv, sys

# ---- bit-exact ArcTan (validated against the full 65536-input dump) ----
COEFFS = (912, 2332, 4022, 5802, 8321, 13905, 41721)

def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v

def arctan(x):
    t = s32(-(s32(x * x) >> 14))
    s = 169
    for c in COEFFS:
        s = s32((s32(s * t) >> 14) + c)
    return s32(s32(s * x) >> 16)

def bios_div(num, den):
    q = abs(num) // abs(den)
    return -q if (num < 0) != (den < 0) else q

def at2(x, y):
    if y == 0:
        return 0 if x >= 0 else 0x8000
    if x == 0:
        return 0x4000 if y >= 0 else 0xC000
    if y >= 0:
        if x >= 0:
            if x >= y: r = arctan(bios_div(y << 14, x))                # oct 0
            else:      r = 0x4000 - arctan(bios_div(x << 14, y))       # oct 1
        else:
            if -x < y: r = 0x4000 - arctan(bios_div(x << 14, y))       # oct 2
            else:      r = 0x8000 + arctan(bios_div(y << 14, x))       # oct 3
    else:
        if x < 0:
            if -x > -y: r = 0x8000 + arctan(bios_div(y << 14, x))      # oct 4
            else:       r = 0xC000 - arctan(bios_div(x << 14, y))      # oct 5
        else:
            if x <= -y: r = 0xC000 - arctan(bios_div(x << 14, y))      # oct 6
            else:       r = 0x10000 + arctan(bios_div(y << 14, x))     # oct 7
    return r & 0xFFFF

def sx(k):
    return k - 0x10000 if k & 0x8000 else k

LINES = {  # line name -> (x, y) from k
    "diag":       lambda s: (s, s),
    "anti":       lambda s: (s, -s),
    "xaxis":      lambda s: (s, 0),
    "yaxis":      lambda s: (0, s),
    "diag_above": lambda s: (s, s + 1),
    "diag_below": lambda s: (s, s - 1),
}

def spot_check():
    known = {(1, 1): 0x2000, (-1, 1): 0x6000, (-1, -1): 0xA000, (1, -1): 0xE000,
             (100, 50): 0x12E4, (50, 100): 0x2D1C, (0x1000, 0x3000): 0x32E5,
             (0, 0): 0x0000, (0x4000, 0): 0x0000, (0, 0x4000): 0x4000,
             (0x4000, 0x4000): 0x2000, (-1, 0): 0x8000, (0, -1): 0xC000}
    bad = {k: (at2(*k), v) for k, v in known.items() if at2(*k) != v}
    print("spot check:", "ALL OK" if not bad else f"MISMATCH {bad}")
    return not bad

def main(resdir):
    spot_check()

    # ---- Sqrt ----
    dev = {"m1": [], "0": [], "p1": []}
    with open(f"{resdir}/sqrt_squares_dump.csv") as f:
        for row in csv.DictReader(f):
            k = int(row["k"])
            m1 = int(row["sqrt_k2_minus1"], 16)
            z  = int(row["sqrt_k2"], 16)
            p1 = int(row["sqrt_k2_plus1"], 16)
            if z != k:
                dev["0"].append((k, z))
            exp_m1 = 0xFFFF if k == 0 else k - 1   # k=0: k*k-1 wraps to 0xFFFFFFFF
            if m1 != exp_m1:
                dev["m1"].append((k, m1))
            if p1 != k:
                dev["p1"].append((k, p1))
    print(f"\nSqrt: deviations  k*k: {len(dev['0'])}  k*k-1: {len(dev['m1'])}  "
          f"k*k+1: {len(dev['p1'])}")
    for tag, d in dev.items():
        for k, v in d[:5]:
            print(f"  [{tag}] k={k}: got {v:#x}")

    # ---- ArcTan2 ----
    hw = {}
    with open(f"{resdir}/arctan2_boundary_dump.csv") as f:
        for row in csv.DictReader(f):
            hw[(row["line"], int(row["k_u16"], 16))] = int(row["r0_out"], 16)
    total_mism = 0
    for line, fn in LINES.items():
        mism = []
        for k in range(65536):
            x, y = fn(sx(k))
            m = at2(x, y)
            if m != hw[(line, k)]:
                mism.append((k, hw[(line, k)], m))
        total_mism += len(mism)
        print(f"at2 {line:11s}: {len(mism)} model mismatches"
              + (f"; first: k=0x{mism[0][0]:04X} hw=0x{mism[0][1]:X} model=0x{mism[0][2]:X}"
                 if mism else ""))
    print(f"at2 total mismatches: {total_mism} / {6*65536}")

    # boundary facts straight from hardware data
    diag_pos = {hw[("diag", k)] for k in range(1, 0x8000)}
    diag_neg = {hw[("diag", k)] for k in range(0x8000, 0x10000)}
    anti_pos = {hw[("anti", k)] for k in range(1, 0x8000)}
    anti_neg = {hw[("anti", k)] for k in range(0x8001, 0x10000)}
    xax_pos  = {hw[("xaxis", k)] for k in range(1, 0x8000)}
    xax_neg  = {hw[("xaxis", k)] for k in range(0x8000, 0x10000)}
    yax_pos  = {hw[("yaxis", k)] for k in range(1, 0x8000)}
    yax_neg  = {hw[("yaxis", k)] for k in range(0x8000, 0x10000)}
    print("\nhardware boundary values (set over all magnitudes):")
    print(f"  (k,k) k>0 : {sorted(hex(v) for v in diag_pos)}")
    print(f"  (k,k) k<0 : {sorted(hex(v) for v in diag_neg)}")
    print(f"  (k,-k) k>0: {sorted(hex(v) for v in anti_pos)}")
    print(f"  (k,-k) k<0: {sorted(hex(v) for v in anti_neg)}")
    print(f"  (k,0) k>0 : {sorted(hex(v) for v in xax_pos)}")
    print(f"  (k,0) k<0 : {sorted(hex(v) for v in xax_neg)}")
    print(f"  (0,k) k>0 : {sorted(hex(v) for v in yax_pos)}")
    print(f"  (0,k) k<0 : {sorted(hex(v) for v in yax_neg)}")
    # near-diagonal convergence: (k,k+1) and (k,k-1) for large k
    for line in ("diag_above", "diag_below"):
        vs = {hw[(line, k)] for k in range(0x4000, 0x8000)}
        print(f"  {line} k in [0x4000,0x7FFF]: {len(vs)} distinct, "
              f"min 0x{min(vs):X} max 0x{max(vs):X}")

if __name__ == "__main__":
    main(sys.argv[1])
