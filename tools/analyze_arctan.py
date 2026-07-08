#!/usr/bin/env python3
"""Analyze the full ArcTan hardware dump.

1. Bit-exact comparison against the extracted-coefficient model (with 32-bit
   MUL wraparound and ASR truncation emulated).
2. Error-curve statistics vs. the ideal atan, in output units (0x8000 = 180°).
"""
import csv, math, sys

COEFFS = (912, 2332, 4022, 5802, 8321, 13905, 41721)

def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v

def model(x16):
    x = x16 - 0x10000 if x16 & 0x8000 else x16      # sign-extend 16 -> int
    t = s32(-(s32(x * x) >> 14))
    s = 169
    for c in COEFFS:
        s = s32((s32(s * t) >> 14) + c)
    return s32(s32(s * x) >> 16)

def ideal(x16):
    x = x16 - 0x10000 if x16 & 0x8000 else x16
    return math.atan(x / 16384.0) * 0x8000 / math.pi

def main(path):
    hw = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            hw[int(row["input_u16"], 16)] = s32(int(row["r0_out"], 16))
    assert len(hw) == 65536, f"expected 65536 rows, got {len(hw)}"

    # 1. bit-exact model comparison
    mism = [(x, hw[x], model(x)) for x in range(65536) if hw[x] != model(x)]
    print(f"model mismatches: {len(mism)}")
    for x, h, m in mism[:10]:
        print(f"  x=0x{x:04X}: hw={h} model={m}")

    # 2. error stats (in output units; 1 unit = 360/65536 deg)
    U2D = 360.0 / 65536.0
    def err(x):
        return hw[x] - ideal(x)

    def maxerr(lo, hi):   # signed x range, inclusive
        w = max(((abs(err(x & 0xFFFF)), x) for x in range(lo, hi + 1)),
                key=lambda p: p[0])
        return w  # (abs_err_units, signed_x)

    e, x = maxerr(-0x4000, 0x4000)
    print(f"|x|<=1.0    : max |err| = {e:.2f} units ({e*U2D:.4f} deg) at x={x:#x}")
    for lo, hi in ((0x4000, 0x5000), (0x5000, 0x6000), (0x6000, 0x7000),
                   (0x7000, 0x7FFF)):
        e, x = maxerr(lo, hi)
        print(f"x in [{lo/16384:.2f},{hi/16384:.2f}]: max |err| = {e:.1f} units "
              f"({e*U2D:.2f} deg) at x={x:#x} (hw={hw[x & 0xFFFF]})")
    e, x = maxerr(-0x8000, -1)
    print(f"negative side: max |err| = {e:.1f} units ({e*U2D:.2f} deg) at x={-(-x):#x}")

    # odd symmetry f(-x) == -f(x)
    asym = [x for x in range(1, 0x8000) if hw[(-x) & 0xFFFF] != -hw[x]]
    print(f"odd-symmetry violations (x=1..0x7FFF): {len(asym)}"
          + (f", first {[hex(a) for a in asym[:5]]}" if asym else ""))

    # spot values for the doc
    print("\nkey outputs (hw):")
    for xs in (0x1000, 0x2000, 0x4000, 0x4800, 0x5000, 0x5800, 0x6000, 0x6800,
               0x7000, 0x7800, 0x7FFF, -0x8000):
        x16 = xs & 0xFFFF
        print(f"  x={xs/16384:+.4f} (0x{x16:04X}) -> {hw[x16]:6d} "
              f"({hw[x16]*U2D:+8.2f} deg; true {ideal(x16)*U2D:+7.2f} deg)")

    # where does the output first turn back / go negative on the positive side?
    peak_x = max(range(0x4000, 0x8000), key=lambda x: hw[x])
    print(f"\npositive-side maximum: hw={hw[peak_x]} at x=0x{peak_x:04X} "
          f"({peak_x/16384:.4f})")
    neg = next(x for x in range(peak_x, 0x8000) if hw[x] < 0)
    print(f"first negative output: x=0x{neg:04X} ({neg/16384:.4f}), hw={hw[neg]}")
    # monotonicity inside |x|<=1
    nonmono = [x for x in range(-0x4000 + 1, 0x4001)
               if hw[x & 0xFFFF] < hw[(x - 1) & 0xFFFF]]
    print(f"non-monotonic steps inside |x|<=1: {len(nonmono)}"
          + (f", e.g. {[hex(v & 0xFFFF) for v in nonmono[:5]]}" if nonmono else ""))
    # global extremes
    gmax = max(range(65536), key=lambda x: hw[x]); gmin = min(range(65536), key=lambda x: hw[x])
    print(f"global max output {hw[gmax]} at 0x{gmax:04X}; "
          f"global min {hw[gmin]} at 0x{gmin:04X}")

if __name__ == "__main__":
    main(sys.argv[1])
