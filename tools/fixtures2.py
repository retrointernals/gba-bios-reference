#!/usr/bin/env python3
"""RegisterRamReset (SWI 0x01) fixture: per-flag-bit I/O snapshot diffs +
palette/VRAM/OAM marker checks. EWRAM/IWRAM clear bits (0/1) are NOT tested —
they would erase the worker itself.
"""
import time, serial, sys, csv
sys.path.insert(0, '.')
import fixtures1
_orig = fixtures1.send
def fast_send(ser, line, quiet=0.25, timeout=40.0):
    return _orig(ser, line, quiet=quiet, timeout=timeout)
fixtures1.send = fast_send
from fixtures1 import Rig, send, parse

PAL, VRAM, OAM = 0x05000000, 0x06000000, 0x07000000

def io_snapshot(rig):
    # 0x04000000-0x040001FF as 256 halfwords, then 0x04000200-0x0400020F as 8
    a = rig.peek16(0x04000000, 0x100)
    b = rig.peek16(0x04000200, 8)
    return a + b

def addr_of(idx):
    return 0x04000000 + idx * 2 if idx < 0x100 else 0x04000200 + (idx - 0x100) * 2

def settle(ser):
    import re
    for i in range(8):
        v = 0x55000000 | (i << 16) | 0x1234
        r = send(ser, f"ping 0x{v:08X}")
        m = re.search(r"pong: 0x([0-9A-Fa-f]+)", r)
        if m and int(m.group(1), 16) == v:
            return True
    return False

def main(out_csv):
    rows = []
    with serial.Serial("/dev/cu.usbmodem1101", 115200, timeout=0.2) as ser:
        time.sleep(0.3)
        print(send(ser, "cal"), flush=True)
        rig = Rig(ser)
        rig.execdelay(100)   # RRR clears up to 96 KiB of VRAM etc.

        for flags in (0x00, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80):
            # markers
            rig.poke16(PAL,  [0x1234])
            rig.poke16(VRAM, [0x5678])
            rig.poke16(OAM,  [0x9ABC])
            before = io_snapshot(rig)
            regs, cyc = rig.swf(0x01, r0=flags, timeout=30)
            if not settle(ser):
                print(f"flags=0x{flags:02X}: LINK LOST, aborting"); return
            after = io_snapshot(rig)
            pal  = rig.peek16(PAL, 1)[0]
            vram = rig.peek16(VRAM, 1)[0]
            oam  = rig.peek16(OAM, 1)[0]
            diffs = [(addr_of(i), before[i], after[i])
                     for i in range(len(before)) if before[i] != after[i]]
            dstr = " ".join(f"0x{a:08X}:{b:04X}->{c:04X}" for a, b, c in diffs)
            mk = (f"pal={'CLEARED' if pal == 0 else f'0x{pal:04X}'} "
                  f"vram={'CLEARED' if vram == 0 else f'0x{vram:04X}'} "
                  f"oam={'CLEARED' if oam == 0 else f'0x{oam:04X}'}")
            print(f"flags=0x{flags:02X}: cycles={cyc} {mk}\n  diffs({len(diffs)}): {dstr}",
                  flush=True)
            rows.append((f"0x{flags:02X}", cyc, mk, dstr))

        rig.execdelay(10)
        print("sanity:", send(ser, "swi 8 0x100000 0 0 0"), flush=True)

    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["flags", "raw_cycles", "markers", "io_diffs"])
        w.writerows(rows)
    print("done ->", out_csv)

if __name__ == "__main__":
    main(sys.argv[1])
