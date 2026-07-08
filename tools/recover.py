#!/usr/bin/env python3
"""Recover a bit-slipped worker link by nudging the slave's shift window.

For k in 0..39: (k>0: clock 1 extra bit), then probe with `ping`. A misaligned
probe returns pong: 0x0 after ~9 s of failed polling; an aligned one returns a
nonzero stale/echoed word. On success: confirm echo, sync, sacrificial ping,
cal, then SWI 0x28 (SoundDriverVsyncOff) twice to kill the PCM DMA that caused
the slip in the first place.
"""
import re, sys, time
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200

def send(ser, line, quiet=1.0, timeout=15.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    last = time.time()
    while time.time() < deadline:
        chunk = ser.read(256)
        if chunk:
            buf += chunk.decode(errors="replace")
            last = time.time()
        elif buf and time.time() - last > quiet:
            break
    return buf.strip()

def pong_of(resp):
    m = re.search(r"pong: 0x([0-9A-Fa-f]+)", resp)
    return int(m.group(1), 16) if m else None

def main():
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.5)
        ser.reset_input_buffer()
        for k in range(40):
            if k > 0:
                print(f"[k={k}] nudge 1:", send(ser, "nudge 1", quiet=0.3, timeout=3), flush=True)
            p = pong_of(send(ser, f"ping 0x5A5A{k:04X}"))
            print(f"[k={k}] probe pong = {hex(p) if p is not None else 'none'}", flush=True)
            if p:  # nonzero -> aligned (stale or echo)
                p2 = pong_of(send(ser, "ping 0xC0FFEE01"))
                print(f"confirm echo -> {hex(p2) if p2 is not None else 'none'}", flush=True)
                if p2 == 0xC0FFEE01:
                    print("ALIGNED. syncing...", flush=True)
                    print(send(ser, "sync"), flush=True)
                    print(send(ser, "ping 0x12345678"), flush=True)  # sacrificial after sync
                    print(send(ser, "ping 0x87654321"), flush=True)
                    print(send(ser, "cal"), flush=True)
                    print(send(ser, "swi 0x28 0 0 0 0"), flush=True)  # SoundDriverVsyncOff: stop PCM DMA
                    print(send(ser, "swi 0x28 0 0 0 0"), flush=True)
                    print(send(ser, "swi 8 4 0 0 0"), flush=True)     # Sqrt(4) sanity
                    print("RECOVERED")
                    return
        print("FAILED to recover after 40 nudges")

if __name__ == "__main__":
    main()
