#!/usr/bin/env python3
"""Minimal serial console helper for the GBA BIOS host (Pico).

Usage:
  gbaser.py cmd "<command>" [timeout_s]     send one line, print reply lines
"""
import sys, time
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200

def send_cmd(ser, line, timeout=3.0):
    ser.reset_input_buffer()
    ser.write((line + "\n").encode())
    ser.flush()
    out = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        chunk = ser.readline()
        if chunk:
            out.append(chunk.decode(errors="replace").rstrip())
            deadline = time.time() + 0.5  # extend a little while data flows
        # stop early once we got at least one line and the port went quiet
    return out

def main():
    if len(sys.argv) < 3 or sys.argv[1] != "cmd":
        print(__doc__)
        sys.exit(1)
    line = sys.argv[2]
    timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)          # allow USB CDC to settle
        for l in send_cmd(ser, line, timeout):
            print(l)

if __name__ == "__main__":
    main()
