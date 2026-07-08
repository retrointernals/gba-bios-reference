#!/usr/bin/env python3
"""Sound SWI cycle measurement with automatic bit-slip recovery.

One command at a time; after any desync, walk the shift window with `nudge 1`
until a ping echoes, then resync + sacrificial ping and retry the measurement.
DMA-restarting SWIs (0x1D VSync, 0x29 VsyncOn) are each followed by 0x28
VsyncOff before the next measurement.
"""
import re, sys, time, csv
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200
REPS = 3

SCR = 0x02010000
MP_INFO  = SCR + 0x2000
MP_TRACK = SCR + 0x2800
SONG     = SCR + 0x3000

# (label, swi, r0..r3, follow_up_vsyncoff, reps)
MEAS = [
    ("SoundDriverMode 0",     0x1B, 0, 0, 0, 0, False, 3),
    ("SoundDriverMode typ",   0x1B, 0x0084F800, 0, 0, 0, False, 3),
    ("SoundDriverMain idle",  0x1C, 0, 0, 0, 0, False, 3),
    ("SoundDriverVSync",      0x1D, 0, 0, 0, 0, True, 3),
    ("SoundDriverVsyncOn",    0x29, 0, 0, 0, 0, True, 3),
    ("SoundDriverVsyncOff",   0x28, 0, 0, 0, 0, False, 3),
    ("SoundChannelClear",     0x1E, 0, 0, 0, 0, False, 3),
    ("MidiKey2Freq k=60",     0x1F, SCR + 0x400, 60, 0, 0, False, 3),
    ("MidiKey2Freq k=200",    0x1F, SCR + 0x400, 200, 0, 0, False, 3),
    ("SoundGetJumpList",      0x2A, SCR + 0x4000, 0, 0, 0, False, 3),
    ("SoundBias 0",           0x19, 0, 0, 0, 0, False, 1),
    ("SoundBias 1",           0x19, 1, 0, 0, 0, False, 1),
    ("SoundBias 1 again",     0x19, 1, 0, 0, 0, False, 3),
    ("MPlayOpen n=4",         0x20, MP_INFO, MP_TRACK, 4, 0, False, 3),
    ("MPlayStop (opened)",    0x22, MP_INFO, 0, 0, 0, False, 3),
    ("MPlayContinue",         0x23, MP_INFO, 0, 0, 0, False, 3),
    ("MPlayStop again",       0x22, MP_INFO, 0, 0, 0, False, 1),
    ("MPlayFadeOut sp=1",     0x24, MP_INFO, 1, 0, 0, False, 3),
    ("SoundDriverInit re",    0x1A, SCR, 0, 0, 0, True, 1),
    ("MPlayStart garbage",    0x21, MP_INFO, SONG, 0, 0, False, 1),
    ("MPlayStop after start", 0x22, MP_INFO, 0, 0, 0, False, 1),
]

RESP_RE = re.compile(
    r"r0=0x([0-9A-Fa-f]+) r1=0x([0-9A-Fa-f]+) r2=0x([0-9A-Fa-f]+) r3=0x([0-9A-Fa-f]+)\s+cycles=(\d+) \(raw (\d+)\)")

def send(ser, line, quiet=0.8, timeout=15.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    last = time.time()
    while time.time() < deadline:
        chunk = ser.read(256)
        if chunk:
            buf += chunk.decode(errors="replace"); last = time.time()
        elif buf and time.time() - last > quiet:
            break
    return buf.strip()

def pong_of(resp):
    m = re.search(r"pong: 0x([0-9A-Fa-f]+)", resp)
    return int(m.group(1), 16) if m else None

def recover(ser):
    print("  !! desync — starting nudge recovery", flush=True)
    for k in range(40):
        if k > 0:
            send(ser, "nudge 1", quiet=0.3, timeout=3)
        if pong_of(send(ser, f"ping 0x5A5A{k:04X}")):
            p2 = pong_of(send(ser, "ping 0xC0FFEE02"))
            if p2 == 0xC0FFEE02:
                send(ser, "sync", quiet=0.5, timeout=5)
                send(ser, "ping 0x11223344")   # sacrificial after sync
                p3 = pong_of(send(ser, "ping 0x44332211"))
                if p3 == 0x44332211:
                    print(f"  !! recovered after {k} nudges", flush=True)
                    return True
    print("  !! recovery FAILED", flush=True)
    return False

def exec_swi(ser, num, r0, r1, r2, r3):
    cmd = f"swi {num} 0x{r0:X} 0x{r1:X} 0x{r2:X} 0x{r3:X}"
    resp = send(ser, cmd)
    m = RESP_RE.search(resp)
    return m, resp

def main():
    out_csv = sys.argv[1]
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        print(send(ser, "cal"), flush=True)
        with open(out_csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["swi", "label", "in_r0", "in_r1", "in_r2", "in_r3",
                        "out_r0", "out_r1", "out_r2", "out_r3", "net_cycles_runs"])
            for label, num, r0, r1, r2, r3, voff, reps in MEAS:
                cycles, regs = [], None
                for rep in range(reps):
                    m, resp = exec_swi(ser, num, r0, r1, r2, r3)
                    if not m:
                        if not recover(ser):
                            print(f"ABORT at {label}")
                            return
                        m, resp = exec_swi(ser, num, r0, r1, r2, r3)
                        if not m:
                            print(f"FAIL {label} even after recovery: {resp!r}")
                            break
                    regs = [int(m.group(i), 16) for i in range(1, 5)]
                    cycles.append(int(m.group(5)))
                if voff:
                    mm, _ = exec_swi(ser, 0x28, 0, 0, 0, 0)
                    if not mm and not recover(ser):
                        print("ABORT: cannot stop DMA")
                        return
                    if not mm:
                        exec_swi(ser, 0x28, 0, 0, 0, 0)
                if cycles:
                    cyc = ";".join(map(str, cycles))
                    print(f"OK   {label:24s} swi=0x{num:02X}  cycles={cyc}  "
                          f"r0=0x{regs[0]:X} r1=0x{regs[1]:X}", flush=True)
                    w.writerow([f"0x{num:02X}", label, f"0x{r0:X}", f"0x{r1:X}",
                                f"0x{r2:X}", f"0x{r3:X}",
                                f"0x{regs[0]:X}", f"0x{regs[1]:X}",
                                f"0x{regs[2]:X}", f"0x{regs[3]:X}", cyc])
                else:
                    w.writerow([f"0x{num:02X}", label, f"0x{r0:X}", f"0x{r1:X}",
                                f"0x{r2:X}", f"0x{r3:X}", "", "", "", "", "ERROR"])
                fh.flush()
    print("done ->", out_csv)

if __name__ == "__main__":
    main()
