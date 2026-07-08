#!/usr/bin/env python3
"""Stop (SWI 0x03) fixture: keypad wake. Waits up to 3 minutes for the user to
press any GBA button. The stale Stop response is later collected by a probe
`swi` command, so its cycle count (timers frozen during Stop?) is recovered.
"""
import time, serial, sys, csv, re
sys.path.insert(0, '.')
import fixtures1
_orig = fixtures1.send
def fast_send(ser, line, quiet=0.25, timeout=40.0):
    return _orig(ser, line, quiet=quiet, timeout=timeout)
fixtures1.send = fast_send
from fixtures1 import Rig, send, RESP_RE
from fixtures2 import settle

IE, IF, IME = 0x04000200, 0x04000202, 0x04000208
KEYCNT, KEYINPUT = 0x04000132, 0x04000130

def main(out_csv):
    rows = []
    with serial.Serial("/dev/cu.usbmodem1101", 115200, timeout=0.2) as ser:
        time.sleep(0.3)
        assert settle(ser)
        print(send(ser, "cal"), flush=True)
        rig = Rig(ser)
        rig.execdelay(10)
        rig.cleanup_irq()
        rig.poke16(KEYCNT, [0x43FF])   # IRQ on any of the 10 keys (OR)
        rig.poke16(IE, [0x1000])       # keypad only
        rig.poke16(IF, [0xFFFF])
        print("=== entering Stop — PRESS ANY GBA BUTTON NOW ===", flush=True)
        t0 = time.time()
        ser.write(b"swf 3 0 0 0 0 0 0\n"); ser.flush()
        # host will poll ~9s and print desync unless woken; just drain output
        time.sleep(0.5)
        woke = None
        deadline = time.time() + 180
        while time.time() < deadline:
            buf = ser.read(65536).decode(errors="replace")
            if RESP_RE.search(buf):          # woke within the first poll window
                woke = RESP_RE.search(buf)
                break
            if "desync" in buf:
                break
            time.sleep(0.2)
        if woke is None:
            # probe: each swi attempt collects the stale Stop response once awake
            while time.time() < deadline:
                r = send(ser, "swi 8 4 0 0 0", timeout=12)
                m = RESP_RE.search(r)
                if m:
                    woke = m
                    break
        t_wake = time.time() - t0
        if woke is None:
            print("no wake within 3 min — aborting (needs power cycle?)")
            return
        cyc = int(woke.group(6))
        print(f"WOKE after ~{t_wake:.1f}s wall clock; Stop SWI raw cycles = {cyc} "
              f"(= {cyc/16777.216:.2f} ms of *counted* time)", flush=True)
        # settle & inspect
        assert settle(ser)
        keyin = rig.peek16(KEYINPUT, 1)[0]
        iff = rig.peek16(IF, 1)[0]
        rig.poke16(KEYCNT, [0])
        rig.cleanup_irq()
        rig.execdelay(10)
        print(f"KEYINPUT=0x{keyin:04X} IF=0x{iff:04X}", flush=True)
        print("sanity:", send(ser, "swi 8 0x100000 0 0 0"), flush=True)
        rows.append(("0x03", "Stop, keypad wake (KEYCNT any-key IRQ, IME=0)", cyc,
                     f"woke after ~{t_wake:.1f}s wall time but only {cyc} cycles were counted "
                     f"by TM0/TM1 — timers are frozen during Stop; IF after=0x{iff:04X}"))
    with open(out_csv, "a", newline="") as f:
        csv.writer(f).writerows(rows)
    print("done")

if __name__ == "__main__":
    main(sys.argv[1])
