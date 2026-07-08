#!/usr/bin/env python3
"""LZ77 VRAM-variant follow-ups:
1. VRAM-safe stream (disp>=2): verify round trip + cycles.
2. Unsafe stream (disp=1): dump full 64-word output for documentation.
"""
import re, sys, time, struct
import serial
from gen_vectors import target_mixed, enc_lz77, dec_lz77

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200

RESP_RE = re.compile(r"cycles=(\d+) \(raw (\d+)\)")

def send(ser, line, quiet=0.8, timeout=20.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""; deadline = time.time() + timeout; last = time.time()
    while time.time() < deadline:
        chunk = ser.read(256)
        if chunk:
            buf += chunk.decode(errors="replace"); last = time.time()
        elif buf and time.time() - last > quiet:
            break
    return buf.strip()

def to_words(b):
    b = b + b"\x00" * (-len(b) % 4)
    return list(struct.unpack("<%dI" % (len(b) // 4), b))

def load_words(ser, words):
    for i in range(0, len(words), 8):
        cmd = "load %d %s" % (i, " ".join("0x%X" % w for w in words[i:i + 8]))
        if "loaded" not in send(ser, cmd, quiet=0.2, timeout=5):
            raise RuntimeError("load failed")

def parse_out(resp, n):
    words = []
    for m in re.finditer(r"out\[\d+\]:((?: 0x[0-9A-Fa-f]+)+)", resp):
        words += [int(x, 16) for x in m.group(1).split()]
    return words[:n]

def enc_lz77_vramsafe(data):
    # like enc_lz77 but disallow disp==1 (the unflushed-halfword hazard)
    out = bytearray(struct.pack("<I", 0x10 | (len(data) << 8)))
    i = 0
    while i < len(data):
        flags = 0; blk = bytearray()
        for b in range(8):
            if i >= len(data):
                break
            best_len, best_disp = 0, 0
            lo = max(0, i - 0x1000)
            for j in range(lo, i - 1):        # j <= i-2 -> disp >= 2
                l = 0
                while (l < 18 and i + l < len(data)
                       and data[j + (l % (i - j))] == data[i + l]):
                    l += 1
                if l >= 3 and l > best_len:
                    best_len, best_disp = l, i - j
            if best_len >= 3:
                flags |= 0x80 >> b
                blk += bytes([((best_len - 3) << 4) | ((best_disp - 1) >> 8),
                              (best_disp - 1) & 0xFF])
                i += best_len
            else:
                blk.append(data[i]); i += 1
        out.append(flags); out += blk
    while len(out) % 4:
        out.append(0)
    return bytes(out)

def run_vec(ser, label, swi, src, expect_words):
    payload = [0] * 64 + to_words(src)
    out_words = 64
    flags = 0b0011 | (out_words << 8)
    load_words(ser, payload)
    resp = send(ser, f"swix {swi} 0x100 0x0 0x0 0x0 0x{flags:X} {len(payload)}")
    m = RESP_RE.search(resp)
    got = parse_out(resp, out_words)
    print(f"{label}: cycles={m.group(1) if m else '??'}")
    if expect_words is not None:
        print("  verify:", "OK" if got == expect_words else "MISMATCH")
    return got

def main():
    D = target_mixed()
    safe = enc_lz77_vramsafe(D)
    assert dec_lz77(safe) == D
    unsafe = enc_lz77(D)
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        print(send(ser, "cal"))
        run_vec(ser, f"lz77v VRAM-safe (disp>=2, {len(safe)}B src)", 0x12, safe, to_words(D))
        got = run_vec(ser, "lz77v unsafe (disp=1)", 0x12, unsafe, None)
        print("  full output words (little-endian):")
        for i in range(0, 64, 8):
            print("   ", " ".join(f"{x:08X}" for x in got[i:i + 8]))
        exp = to_words(D)
        print("  expected:")
        for i in range(0, 64, 8):
            print("   ", " ".join(f"{x:08X}" for x in exp[i:i + 8]))

if __name__ == "__main__":
    main()
