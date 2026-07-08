#!/usr/bin/env python3
"""bdump campaign driver: Sqrt perfect-squares ±1 and ArcTan2 octant boundaries.

Runs 9 full k-sweeps (k = 0..0xFFFF each) over the host `bdump` command and
writes two consolidated CSVs:
  sqrt_squares_dump.csv      k, sqrt(k*k-1), sqrt(k*k), sqrt(k*k+1)
  arctan2_boundary_dump.csv  line, k, r0_out   (line = diag/anti/xaxis/yaxis/
                                                diag_above/diag_below)
"""
import re, sys, time
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200
CHUNK = 4096
GAP = 300

SWEEPS = [  # (name, swi, mode, param)
    ("sqrt_m1",    0x08, 1, -1),
    ("sqrt_0",     0x08, 1, 0),
    ("sqrt_p1",    0x08, 1, 1),
    ("diag",       0x0A, 2, 0),   # (k, k)
    ("anti",       0x0A, 3, 0),   # (k, -k)
    ("xaxis",      0x0A, 4, 0),   # (k, 0)
    ("yaxis",      0x0A, 5, 0),   # (0, k)
    ("diag_above", 0x0A, 6, 1),   # (k, k+1): |y|>|x| side
    ("diag_below", 0x0A, 6, -1),  # (k, k-1): |x|>|y| side
]

def send(ser, line, quiet=1.0, timeout=30.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    last = time.time()
    while time.time() < deadline:
        chunk = ser.read(4096)
        if chunk:
            buf += chunk.decode(errors="replace"); last = time.time()
            if buf.rstrip().endswith("DONE") or "DESYNC" in buf:
                break
        elif buf and time.time() - last > quiet:
            break
    return buf

def pong_of(resp):
    m = re.search(r"pong: 0x([0-9A-Fa-f]+)", resp)
    return int(m.group(1), 16) if m else None

def settle(ser, tries=8):
    for i in range(tries):
        v = 0x77000000 | (i << 16) | 0xBEEF
        if pong_of(send(ser, f"ping 0x{v:08X}", quiet=0.6, timeout=15)) == v:
            return True
    return False

def recover(ser):
    print("  !! desync — nudge recovery", flush=True)
    for k in range(40):
        if k > 0:
            send(ser, "nudge 1", quiet=0.3, timeout=3)
        if pong_of(send(ser, f"ping 0x5A5A{k:04X}", quiet=0.8, timeout=15)):
            send(ser, "sync", quiet=0.5, timeout=5)
            if settle(ser):
                print(f"  !! recovered after {k} nudges", flush=True)
                return True
    return False

def dump_chunk(ser, swi, mode, param, start, end):
    resp = send(ser, f"bdump {swi} {mode} 0x{start:X} 0x{end:X} {param}",
                quiet=3.0, timeout=(end - start + 1) * 0.05 + 60)
    vals = []
    desync = None
    for line in resp.splitlines():
        line = line.strip()
        if line.startswith("DESYNC"):
            desync = int(line.split()[1], 16); break
        if line == "DONE":
            break
        if re.fullmatch(r"(?:[0-9A-F]{8} ?)+", line):
            vals += [int(x, 16) for x in line.split()]
    return vals, desync

def full_sweep(ser, name, swi, mode, param):
    out = []
    x = 0
    t0 = time.time()
    while x <= 0xFFFF:
        end = min(x + CHUNK - 1, 0xFFFF)
        vals, desync = dump_chunk(ser, swi, mode, param, x, end)
        out += vals
        if desync is not None or len(vals) != end - x + 1:
            print(f"  {name}: chunk 0x{x:04X} incomplete ({len(vals)}), recovering",
                  flush=True)
            if not recover(ser):
                raise RuntimeError("unrecoverable desync")
            send(ser, f"gap {GAP}", quiet=0.3, timeout=3)
        x += len(vals)
    print(f"sweep {name}: 65536 values in {(time.time()-t0)/60:.1f} min", flush=True)
    return out

def main(outdir):
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        if not settle(ser):
            print("cannot settle link"); sys.exit(1)
        send(ser, f"gap {GAP}", quiet=0.3, timeout=3)
        data = {}
        for name, swi, mode, param in SWEEPS:
            data[name] = full_sweep(ser, name, swi, mode, param)
        send(ser, "gap 2000", quiet=0.3, timeout=3)

    with open(f"{outdir}/sqrt_squares_dump.csv", "w") as f:
        f.write("k,sqrt_k2_minus1,sqrt_k2,sqrt_k2_plus1\n")
        for k in range(65536):
            f.write(f"{k},0x{data['sqrt_m1'][k]:X},0x{data['sqrt_0'][k]:X},"
                    f"0x{data['sqrt_p1'][k]:X}\n")
    with open(f"{outdir}/arctan2_boundary_dump.csv", "w") as f:
        f.write("line,k_u16,r0_out\n")
        for name in ("diag", "anti", "xaxis", "yaxis", "diag_above", "diag_below"):
            for k in range(65536):
                f.write(f"{name},0x{k:04X},0x{data[name][k]:X}\n")
    print("campaign complete", flush=True)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
