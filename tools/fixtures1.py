#!/usr/bin/env python3
"""Blacklisted-SWI fixtures, part 1 (fully automatic): Halt, CustomHalt(halt),
IntrWait (r0=1 / r0=0 pending / r0=0 not-pending), VBlankIntrWait.

Memory/register setup is done through CpuSet pokes (swix); the SWI under test
runs via the no-blacklist `swf` opcode. Wake source: Timer 2 IRQ (prescaler
1024). The user IRQ handler (10 words, assembled offline) acknowledges IF and
mirrors bits into the BIOS IRQ flag word 0x03007FF8.
"""
import re, sys, time, csv
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200

IE, IF, IME    = 0x04000200, 0x04000202, 0x04000208
TM2L, TM2H     = 0x04000108, 0x0400010A
DISPSTAT       = 0x04000004
HANDLER        = 0x03005000
HPTR, BIOSIF   = 0x03007FFC, 0x03007FF8

HANDLER_WORDS = [0xE3A00301, 0xE2800C02, 0xE1D010B2, 0xE1C010B2, 0xE59F200C,
                 0xE1D230B0, 0xE1833001, 0xE1C230B0, 0xE12FFF1E, 0x03007FF8]

RESP_RE = re.compile(
    r"r0=0x([0-9A-Fa-f]+) r1=0x([0-9A-Fa-f]+) r2=0x([0-9A-Fa-f]+) r3=0x([0-9A-Fa-f]+)\s+cycles=(\d+) \(raw (\d+)\)")

def send(ser, line, quiet=0.8, timeout=30.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    last = time.time()
    while time.time() < deadline:
        c = ser.read(4096)
        if c:
            buf += c.decode(errors="replace"); last = time.time()
        elif buf and time.time() - last > quiet:
            break
    return buf.strip()

def parse(resp):
    m = RESP_RE.search(resp)
    if not m:
        raise RuntimeError(f"bad response: {resp!r}")
    return [int(m.group(i), 16) for i in range(1, 5)], int(m.group(6))  # regs, raw cycles

def parse_out(resp, n):
    words = []
    for m in re.finditer(r"out\[\d+\]:((?: 0x[0-9A-Fa-f]+)+)", resp):
        words += [int(x, 16) for x in m.group(1).split()]
    return words[:n]

class Rig:
    def __init__(self, ser):
        self.ser = ser
    def load(self, words):
        for i in range(0, len(words), 8):
            r = send(self.ser, "load %d %s" % (i, " ".join("0x%X" % w for w in words[i:i+8])),
                     quiet=0.2, timeout=5)
            assert "loaded" in r, r
    def poke16(self, addr, halfwords):
        words, hw = [], list(halfwords)
        if len(hw) % 2: hw.append(0)          # pad; CpuSet count is in halfwords
        for i in range(0, len(hw), 2):
            words.append(hw[i] | (hw[i+1] << 16))
        self.load(words)
        n = len(halfwords)
        resp = send(self.ser, f"swix 0x0B 0 0x{addr:X} {n} 0 0x1 {len(words)}")
        parse(resp)
    def poke32(self, addr, words):
        self.load(list(words))
        resp = send(self.ser, f"swix 0x0B 0 0x{addr:X} 0x{len(words) | (1<<26):X} 0 0x1 {len(words)}")
        parse(resp)
    def peek16(self, addr, n_hw):
        ow = (n_hw + 1) // 2
        resp = send(self.ser, f"swix 0x0B 0x{addr:X} 0 {n_hw} 0 0x{0x2 | (ow << 8):X} 0")
        parse(resp)
        words = parse_out(resp, ow)
        hws = []
        for w in words:
            hws += [w & 0xFFFF, w >> 16]
        return hws[:n_hw]
    def swf(self, num, r0=0, r1=0, r2=0, r3=0, timeout=30):
        resp = send(self.ser, f"swf {num} 0x{r0:X} 0x{r1:X} 0x{r2:X} 0x{r3:X} 0 0", timeout=timeout)
        return parse(resp)
    def execdelay(self, ms):
        send(self.ser, f"execdelay {ms}", quiet=0.3, timeout=5)
    def cleanup_irq(self):
        self.poke16(TM2H, [0])          # stop TM2
        self.poke16(IF, [0xFFFF])       # ack everything
        self.poke16(IE, [0])
        self.poke16(IME, [0])
        self.poke16(BIOSIF, [0])

def main(out_csv):
    results = []
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        print(send(ser, "cal"), flush=True)
        rig = Rig(ser)

        # install IRQ handler once
        rig.poke32(HANDLER, HANDLER_WORDS)
        rig.poke32(HPTR, [HANDLER])
        got = rig.peek16(HANDLER, 2)
        assert got[0] == 0x0301 and got[1] == 0xE3A0, f"handler verify failed: {got}"
        print("IRQ handler installed at 0x03005000", flush=True)

        def arm_tm2(ms):
            ticks = int(ms * 16777.216 / 1024)
            rig.poke16(TM2H, [0])
            rig.poke16(IF, [0xFFFF])
            rig.poke16(TM2L, [0x10000 - ticks])
            rig.poke16(TM2H, [0x00C3])   # enable | IRQ | prescaler 1024
            return ticks * 1024          # period in cycles from *now*

        # ---- A. Halt via TM2, IME=0 ----
        for ms in (300, 150):
            rig.cleanup_irq()
            rig.poke16(IE, [0x0020])
            rig.execdelay(ms + 150)
            arm_tm2(ms)
            regs, cyc = rig.swf(0x02, timeout=40)
            ime = rig.peek16(IME, 1)[0]
            rig.cleanup_irq()
            print(f"Halt tm2={ms}ms: cycles={cyc} (~{cyc/16777.216:.1f} ms) IME after={ime}", flush=True)
            results.append(("0x02", f"Halt wake TM2 {ms}ms IME=0", cyc,
                            f"halted ~{cyc/16777.216:.1f}ms; woke with IME=0; IME after={ime}"))

        # ---- B. CustomHalt r2=0 (halt path) ----
        rig.cleanup_irq()
        rig.poke16(IE, [0x0020])
        rig.execdelay(450)
        arm_tm2(300)
        regs, cyc = rig.swf(0x27, r2=0, timeout=40)
        rig.cleanup_irq()
        print(f"CustomHalt r2=0 tm2=300ms: cycles={cyc} (~{cyc/16777.216:.1f} ms)", flush=True)
        results.append(("0x27", "CustomHalt r2=0 wake TM2 300ms", cyc,
                        f"halted ~{cyc/16777.216:.1f}ms (same as Halt)"))

        # ---- C. IntrWait ----
        # C1: r0=1 (wait new), TM2 300ms
        rig.cleanup_irq()
        rig.poke16(IE, [0x0020])
        rig.execdelay(450)
        arm_tm2(300)
        regs, cyc = rig.swf(0x04, r0=1, r1=0x0020, timeout=40)
        ime = rig.peek16(IME, 1)[0]
        bif = rig.peek16(BIOSIF, 1)[0]
        rig.cleanup_irq()
        print(f"IntrWait r0=1: cycles={cyc} (~{cyc/16777.216:.1f} ms) IME after={ime} BIOS_IF after=0x{bif:X}", flush=True)
        results.append(("0x04", "IntrWait r0=1 TIMER2 (TM2 300ms)", cyc,
                        f"waited ~{cyc/16777.216:.1f}ms; IME left ={ime}; BIOS_IF consumed (0x{bif:X})"))

        # C2: r0=0 with flag ALREADY pending -> immediate return, no halt
        rig.cleanup_irq()
        rig.poke16(BIOSIF, [0x0020])
        rig.execdelay(30)
        regs, cyc = rig.swf(0x04, r0=0, r1=0x0020, timeout=20)
        ime = rig.peek16(IME, 1)[0]
        bif = rig.peek16(BIOSIF, 1)[0]
        rig.cleanup_irq()
        print(f"IntrWait r0=0 pending: cycles={cyc} IME after={ime} BIOS_IF=0x{bif:X}", flush=True)
        results.append(("0x04", "IntrWait r0=0, flag pre-set", cyc,
                        f"immediate return ({cyc} cyc, no halt); flag consumed (BIOS_IF=0x{bif:X}); IME={ime}"))

        # C3: r0=0 with flag NOT pending -> halts like r0=1
        rig.cleanup_irq()
        rig.poke16(IE, [0x0020])
        rig.execdelay(450)
        arm_tm2(300)
        regs, cyc = rig.swf(0x04, r0=0, r1=0x0020, timeout=40)
        rig.cleanup_irq()
        print(f"IntrWait r0=0 not pending: cycles={cyc} (~{cyc/16777.216:.1f} ms)", flush=True)
        results.append(("0x04", "IntrWait r0=0, flag clear (TM2 300ms)", cyc,
                        f"halted ~{cyc/16777.216:.1f}ms then returned"))

        # ---- D. VBlankIntrWait x3 ----
        ds = rig.peek16(DISPSTAT, 1)[0]
        for i in range(3):
            rig.cleanup_irq()
            rig.poke16(DISPSTAT, [ds | 0x0008])
            rig.poke16(IE, [0x0001])
            rig.execdelay(60)
            regs, cyc = rig.swf(0x05, timeout=20)
            rig.cleanup_irq()
            rig.poke16(DISPSTAT, [ds])
            print(f"VBlankIntrWait #{i}: cycles={cyc} (~{cyc/16777.216:.2f} ms)", flush=True)
            results.append(("0x05", f"VBlankIntrWait run {i}", cyc,
                            f"returned after ~{cyc/16777.216:.2f}ms (<= 1 frame 16.74ms)"))

        rig.execdelay(10)
        # sanity: normal op still fine
        r = send(ser, "swi 8 0x100000 0 0 0")
        print("sanity:", r, flush=True)

    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["swi", "test", "raw_cycles", "finding"])
        w.writerows(results)
    print("done ->", out_csv)

if __name__ == "__main__":
    main(sys.argv[1])
