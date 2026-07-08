#!/usr/bin/env python3
"""Batch cycle measurement, phase 1: register-arg SWIs via current firmware.

Runs each `swi` command REPS times, parses r0-r3 + cycles, writes CSV.
"""
import re, sys, time, csv
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200
REPS = 3

SCR  = 0x02010000        # worker scratch (EWRAM, 32 KiB)
SCR2 = 0x02014000
IWA  = 0x03004000        # free IWRAM (worker code ~2 KiB at 0x03000000, stack at top)
IWB  = 0x03004800

# (label, swi_num, r0, r1, r2, r3)
MEAS = [
    # --- Div 0x06 (r0=num, r1=den) ---
    ("Div 100/7",            0x06, 100, 7, 0, 0),
    ("Div 1/1",              0x06, 1, 1, 0, 0),
    ("Div 0/1",              0x06, 0, 1, 0, 0),
    ("Div 0x7FFFFFFF/1",     0x06, 0x7FFFFFFF, 1, 0, 0),
    ("Div 0x7FFFFFFF/3",     0x06, 0x7FFFFFFF, 3, 0, 0),
    ("Div -100/7",           0x06, 0xFFFFFF9C, 7, 0, 0),
    ("Div 100/-7",           0x06, 100, 0xFFFFFFF9, 0, 0),
    ("Div -100/-7",          0x06, 0xFFFFFF9C, 0xFFFFFFF9, 0, 0),
    ("Div INT_MIN/-1",       0x06, 0x80000000, 0xFFFFFFFF, 0, 0),
    ("Div 1/0x7FFFFFFF",     0x06, 1, 0x7FFFFFFF, 0, 0),
    # --- DivArm 0x07 (r0=den, r1=num) ---
    ("DivArm 100/7",         0x07, 7, 100, 0, 0),
    ("DivArm 0x7FFFFFFF/1",  0x07, 1, 0x7FFFFFFF, 0, 0),
    # --- Sqrt 0x08 ---
    ("Sqrt 0",               0x08, 0, 0, 0, 0),
    ("Sqrt 1",               0x08, 1, 0, 0, 0),
    ("Sqrt 2",               0x08, 2, 0, 0, 0),
    ("Sqrt 0x100000",        0x08, 0x100000, 0, 0, 0),
    ("Sqrt 0x10000",         0x08, 0x10000, 0, 0, 0),
    ("Sqrt 0xFFFF*0xFFFF",   0x08, 0xFFFE0001, 0, 0, 0),
    ("Sqrt 0xFFFFFFFF",      0x08, 0xFFFFFFFF, 0, 0, 0),
    ("Sqrt 0x7FFFFFFF",      0x08, 0x7FFFFFFF, 0, 0, 0),
    # --- ArcTan 0x09 ---
    ("ArcTan 0",             0x09, 0, 0, 0, 0),
    ("ArcTan 0x1000",        0x09, 0x1000, 0, 0, 0),
    ("ArcTan 0x4000",        0x09, 0x4000, 0, 0, 0),
    ("ArcTan 0x7FFF",        0x09, 0x7FFF, 0, 0, 0),
    ("ArcTan -0x8000",       0x09, 0xFFFF8000, 0, 0, 0),
    # --- ArcTan2 0x0A (r0=x, r1=y) ---
    ("ArcTan2 (0,0)",        0x0A, 0, 0, 0, 0),
    ("ArcTan2 (0x4000,0)",   0x0A, 0x4000, 0, 0, 0),
    ("ArcTan2 (0,0x4000)",   0x0A, 0, 0x4000, 0, 0),
    ("ArcTan2 (0x4000,0x4000)", 0x0A, 0x4000, 0x4000, 0, 0),
    ("ArcTan2 (-1,-1)",      0x0A, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0),
    ("ArcTan2 (0x1000,0x3000)", 0x0A, 0x1000, 0x3000, 0, 0),
    # --- CpuSet 0x0B (EWRAM scratch) ---
    ("CpuSet cp16 n=4 EW",    0x0B, SCR, SCR2, 4, 0),
    ("CpuSet cp16 n=64 EW",   0x0B, SCR, SCR2, 64, 0),
    ("CpuSet cp16 n=256 EW",  0x0B, SCR, SCR2, 256, 0),
    ("CpuSet cp32 n=64 EW",   0x0B, SCR, SCR2, 64 | (1 << 26), 0),
    ("CpuSet cp32 n=256 EW",  0x0B, SCR, SCR2, 256 | (1 << 26), 0),
    ("CpuSet fill16 n=64 EW", 0x0B, SCR, SCR2, 64 | (1 << 24), 0),
    ("CpuSet fill32 n=64 EW", 0x0B, SCR, SCR2, 64 | (1 << 24) | (1 << 26), 0),
    ("CpuSet cp32 n=64 IW",   0x0B, IWA, IWB, 64 | (1 << 26), 0),
    ("CpuSet cp16 n=64 IW",   0x0B, IWA, IWB, 64, 0),
    ("CpuSet src=BIOS guard", 0x0B, 0x00000100, SCR2, 4, 0),
    # --- CpuFastSet 0x0C ---
    ("CpuFastSet cp n=8 EW",   0x0C, SCR, SCR2, 8, 0),
    ("CpuFastSet cp n=64 EW",  0x0C, SCR, SCR2, 64, 0),
    ("CpuFastSet cp n=256 EW", 0x0C, SCR, SCR2, 256, 0),
    ("CpuFastSet fill n=64 EW",0x0C, SCR, SCR2, 64 | (1 << 24), 0),
    ("CpuFastSet cp n=64 IW",  0x0C, IWA, IWB, 64, 0),
    ("CpuFastSet cp n=12 EW",  0x0C, SCR, SCR2, 12, 0),  # non-multiple-of-8
    # --- GetBiosChecksum 0x0D ---
    ("GetBiosChecksum",       0x0D, 0, 0, 0, 0),
    # --- BgAffineSet 0x0E / ObjAffineSet 0x0F ---
    ("BgAffineSet n=1",       0x0E, SCR, SCR2, 1, 0),
    ("BgAffineSet n=4",       0x0E, SCR, SCR2, 4, 0),
    ("ObjAffineSet n=1 off2", 0x0F, SCR, SCR2, 1, 2),
    ("ObjAffineSet n=4 off2", 0x0F, SCR, SCR2, 4, 2),
    ("ObjAffineSet n=1 off8", 0x0F, SCR, SCR2, 1, 8),
]

# Sound block: order matters. Init enables PCM DMA; VsyncOff right after stops it
# so later timings stay clean. MPlayStart with a garbage song header goes last
# in the block, bracketed by MPlayStop.
MP_INFO  = SCR + 0x2000
MP_TRACK = SCR + 0x2800
SONG     = SCR + 0x3000
MEAS_SOUND = [
    ("SoundDriverInit",       0x1A, SCR, 0, 0, 0),
    ("SoundDriverVsyncOff a", 0x28, 0, 0, 0, 0),
    ("SoundDriverMode 0",     0x1B, 0, 0, 0, 0),
    ("SoundDriverMode typ",   0x1B, 0x0084F800, 0, 0, 0),
    ("SoundDriverMain",       0x1C, 0, 0, 0, 0),
    ("SoundDriverVSync",      0x1D, 0, 0, 0, 0),
    ("SoundDriverVsyncOff b", 0x28, 0, 0, 0, 0),
    ("SoundDriverVsyncOn",    0x29, 0, 0, 0, 0),
    ("SoundDriverVsyncOff c", 0x28, 0, 0, 0, 0),
    ("SoundChannelClear",     0x1E, 0, 0, 0, 0),
    ("MidiKey2Freq k=60",     0x1F, SCR + 0x400, 60, 0, 0),
    ("MidiKey2Freq k=200",    0x1F, SCR + 0x400, 200, 0, 0),
    ("SoundGetJumpList",      0x2A, SCR2, 0, 0, 0),
    ("SoundBias 0",           0x19, 0, 0, 0, 0),
    ("SoundBias 1",           0x19, 1, 0, 0, 0),
    ("MPlayOpen n=4",         0x20, MP_INFO, MP_TRACK, 4, 0),
    ("MPlayStop (opened)",    0x22, MP_INFO, 0, 0, 0),
    ("MPlayContinue",         0x23, MP_INFO, 0, 0, 0),
    ("MPlayStop again",       0x22, MP_INFO, 0, 0, 0),
    ("MPlayFadeOut sp=1",     0x24, MP_INFO, 1, 0, 0),
    ("MPlayStart garbage",    0x21, MP_INFO, SONG, 0, 0),
    ("MPlayStop after start", 0x22, MP_INFO, 0, 0, 0),
]

RESP_RE = re.compile(
    r"r0=0x([0-9A-Fa-f]+) r1=0x([0-9A-Fa-f]+) r2=0x([0-9A-Fa-f]+) r3=0x([0-9A-Fa-f]+)\s+cycles=(\d+) \(raw (\d+)\)")

def send(ser, line, timeout=5.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    while time.time() < deadline:
        chunk = ser.read(256)
        if chunk:
            buf += chunk.decode(errors="replace")
            if "\n" in buf and not ser.in_waiting:
                time.sleep(0.05)
                if not ser.in_waiting:
                    break
    return buf.strip()

def run_meas(ser, meas, writer, fh):
    for label, num, r0, r1, r2, r3 in meas:
        cmd = f"swi {num} 0x{r0:X} 0x{r1:X} 0x{r2:X} 0x{r3:X}"
        cycles, raws, regs, errs = [], [], None, []
        for _ in range(REPS):
            resp = send(ser, cmd)
            m = RESP_RE.search(resp)
            if not m:
                errs.append(resp)
                continue
            regs = [int(m.group(i), 16) for i in range(1, 5)]
            cycles.append(int(m.group(5))); raws.append(int(m.group(6)))
        if not cycles:
            print(f"FAIL {label}: {errs[-1] if errs else 'no response'}")
            writer.writerow([f"0x{num:02X}", label, f"0x{r0:X}", f"0x{r1:X}",
                             f"0x{r2:X}", f"0x{r3:X}", "", "", "", "", "ERROR"])
            fh.flush()
            continue
        cyc = ";".join(str(c) for c in cycles)
        print(f"OK   {label:26s} swi=0x{num:02X}  cycles={cyc}  "
              f"r0=0x{regs[0]:X} r1=0x{regs[1]:X} r2=0x{regs[2]:X} r3=0x{regs[3]:X}")
        writer.writerow([f"0x{num:02X}", label, f"0x{r0:X}", f"0x{r1:X}",
                         f"0x{r2:X}", f"0x{r3:X}",
                         f"0x{regs[0]:X}", f"0x{regs[1]:X}", f"0x{regs[2]:X}", f"0x{regs[3]:X}",
                         cyc])
        fh.flush()

def main():
    out_csv = sys.argv[1] if len(sys.argv) > 1 else "phase1.csv"
    block = sys.argv[2] if len(sys.argv) > 2 else "all"
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        print(send(ser, "cal"))
        print(send(ser, "cal"))
        with open(out_csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["swi", "label", "in_r0", "in_r1", "in_r2", "in_r3",
                        "out_r0", "out_r1", "out_r2", "out_r3", "net_cycles_runs"])
            if block in ("all", "math"):
                run_meas(ser, MEAS, w, fh)
            if block in ("all", "sound"):
                run_meas(ser, MEAS_SOUND, w, fh)
    print("done ->", out_csv)

if __name__ == "__main__":
    main()
