#!/usr/bin/env python3
"""Phase 2: decompression/BitUnPack cycle measurement via load/swix.

Payload layout in worker scratch (0x02010000):
  bytes 0x000..0x0FF : destination area (sent as zeros)
  bytes 0x100..      : compressed source (BitUnPack: info @0x100, src @0x110)
Readback of the destination verifies the round trip against the expected output.
"""
import re, sys, time, csv, struct
import serial
from vectors import VECTORS

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200
REPS = 3

RESP_RE = re.compile(
    r"r0=0x([0-9A-Fa-f]+) r1=0x([0-9A-Fa-f]+) r2=0x([0-9A-Fa-f]+) r3=0x([0-9A-Fa-f]+)\s+cycles=(\d+) \(raw (\d+)\)")

def send(ser, line, quiet=0.8, timeout=20.0):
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
            if pong_of(send(ser, "ping 0xC0FFEE03")) == 0xC0FFEE03:
                send(ser, "sync", quiet=0.5, timeout=5)
                send(ser, "ping 0x11223344")
                if pong_of(send(ser, "ping 0x44332211")) == 0x44332211:
                    print(f"  !! recovered after {k} nudges", flush=True)
                    return True
    return False

def to_words(b):
    b = b + b"\x00" * (-len(b) % 4)
    return list(struct.unpack("<%dI" % (len(b) // 4), b))

def load_words(ser, words):
    for i in range(0, len(words), 8):
        chunk = words[i:i + 8]
        cmd = "load %d %s" % (i, " ".join("0x%X" % w for w in chunk))
        resp = send(ser, cmd, quiet=0.2, timeout=5)
        if "loaded" not in resp:
            print("  load failed:", resp)
            return False
    return True

def parse_out(resp, n):
    words = []
    for m in re.finditer(r"out\[\d+\]:((?: 0x[0-9A-Fa-f]+)+)", resp):
        words += [int(x, 16) for x in m.group(1).split()]
    return words[:n]

def main():
    out_csv = sys.argv[1]
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        print(send(ser, "cal"), flush=True)
        with open(out_csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["swi", "label", "src_bytes", "out_bytes",
                        "verify", "net_cycles_runs"])
            for name, v in VECTORS.items():
                swi, src, expect = v["swi"], v["src"], v["expect"]
                payload = [0] * 64
                if "info" in v:
                    payload += to_words(v["info"] + b"\x00" * 8)[:4]
                    payload += to_words(src)
                    r0, r1, r2, r3 = 0x110, 0, 0x100, 0
                    regf = 0b0111
                else:
                    payload += to_words(src)
                    r0, r1, r2, r3 = 0x100, 0, 0, 0
                    regf = 0b0011
                out_words = (len(expect) + 3) // 4
                flags = regf | (out_words << 8)
                if not load_words(ser, payload):
                    return
                cmd = (f"swix {swi} 0x{r0:X} 0x{r1:X} 0x{r2:X} 0x{r3:X} "
                       f"0x{flags:X} {len(payload)}")
                cycles, verify = [], "-"
                for rep in range(REPS):
                    resp = send(ser, cmd)
                    m = RESP_RE.search(resp)
                    if not m:
                        if not recover(ser):
                            print(f"ABORT at {name}")
                            return
                        resp = send(ser, cmd)
                        m = RESP_RE.search(resp)
                        if not m:
                            print(f"FAIL {name}: {resp!r}")
                            break
                    cycles.append(int(m.group(5)))
                    if out_words:
                        got = parse_out(resp, out_words)
                        exp = to_words(expect)
                        verify = "OK" if got == exp else "MISMATCH"
                        if verify == "MISMATCH" and rep == 0:
                            for i, (a, b) in enumerate(zip(got, exp)):
                                if a != b:
                                    print(f"    first diff word {i}: got 0x{a:08X} exp 0x{b:08X}")
                                    break
                            print(f"    got {len(got)}/{out_words} words")
                    else:
                        verify = "n/a"
                cyc = ";".join(map(str, cycles))
                print(f"{'OK  ' if verify in ('OK','n/a') else 'BAD '} {name:18s} "
                      f"swi=0x{swi:02X} verify={verify} cycles={cyc}", flush=True)
                w.writerow([f"0x{swi:02X}", name, len(src), len(expect), verify, cyc])
                fh.flush()

            # Bonus: CpuFastSet count=12 overshoot check — sentinel dst, readback 24 words.
            sentinel = [0xEEEEEEEE] * 64
            srcw = [0x01010101 * (i + 1) for i in range(24)]
            if load_words(ser, sentinel + srcw):
                cmd = f"swix 12 0x100 0x0 0xC 0x0 0x{(0b0011 | (24 << 8)):X} 88"
                resp = send(ser, cmd)
                m = RESP_RE.search(resp)
                if m:
                    got = parse_out(resp, 24)
                    print("CpuFastSet n=12 overshoot readback:", flush=True)
                    print("  " + " ".join(f"{x:08X}" for x in got), flush=True)
                    w.writerow(["0x0C", "cpufastset_n12_overshoot", 96, 96,
                                "see_log", m.group(5)])
    print("done ->", out_csv)

if __name__ == "__main__":
    main()
