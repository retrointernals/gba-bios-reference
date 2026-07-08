#!/usr/bin/env python3
"""ArcTan full-dump driver.

  atdump_drv.py test              stability test: same range at gap 2000/500/300
  atdump_drv.py full <out.csv> [gap_us]   dump -0x8000..0x7FFF (as u16 0..0xFFFF)
                                          in chunks with desync recovery+resume
"""
import re, sys, time
import serial

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200
CHUNK = 4096

def send(ser, line, quiet=1.0, timeout=30.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    last = time.time()
    while time.time() < deadline:
        chunk = ser.read(4096)
        if chunk:
            buf += chunk.decode(errors="replace"); last = time.time()
            if buf.rstrip().endswith(("DONE", "FAILED")) or "DESYNC" in buf:
                break
        elif buf and time.time() - last > quiet:
            break
    return buf

def pong_of(resp):
    m = re.search(r"pong: 0x([0-9A-Fa-f]+)", resp)
    return int(m.group(1), 16) if m else None

def recover(ser):
    print("  !! desync — nudge recovery", flush=True)
    for k in range(40):
        if k > 0:
            send(ser, "nudge 1", quiet=0.3, timeout=3)
        if pong_of(send(ser, f"ping 0x5A5A{k:04X}", quiet=0.8, timeout=15)):
            if pong_of(send(ser, "ping 0xC0FFEE04", quiet=0.8, timeout=15)) == 0xC0FFEE04:
                send(ser, "sync", quiet=0.5, timeout=5)
                send(ser, "ping 0x11223344", quiet=0.8, timeout=15)
                if pong_of(send(ser, "ping 0x44332211", quiet=0.8, timeout=15)) == 0x44332211:
                    print(f"  !! recovered after {k} nudges", flush=True)
                    return True
    return False

def dump_range(ser, start, end, timeout):
    """Returns (values, desync_at or None)."""
    resp = send(ser, f"atdump 0x{start:X} 0x{end:X}", quiet=3.0, timeout=timeout)
    vals = []
    desync = None
    for line in resp.splitlines():
        line = line.strip()
        if line.startswith(("AT ", "atdump")):
            continue
        if line.startswith("DESYNC"):
            desync = int(line.split()[1], 16)
            break
        if line == "DONE":
            break
        if re.fullmatch(r"(?:[0-9A-F]{8} ?)+", line):
            vals += [int(x, 16) for x in line.split()]
    return vals, desync

def set_gap(ser, us):
    print(send(ser, f"gap {us}", quiet=0.3, timeout=3).strip(), flush=True)

def cmd_test():
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        start, end = 0x3E00, 0x41FF   # 1024 inputs around x=1.0
        results = {}
        for gap in (2000, 500, 300):
            set_gap(ser, gap)
            t0 = time.time()
            vals, desync = dump_range(ser, start, end, timeout=120)
            dt = time.time() - t0
            print(f"gap={gap}us: {len(vals)} values in {dt:.1f}s "
                  f"({dt/max(len(vals),1)*1000:.1f} ms/val), desync={desync}", flush=True)
            results[gap] = vals
            if desync is not None and not recover(ser):
                print("recovery failed"); return
        ok = results[2000] == results[500] == results[300] and len(results[2000]) == 1024
        print("consistency:", "PASS" if ok else "FAIL", flush=True)
        set_gap(ser, 2000)

def cmd_full(out_path, gap):
    t_start = time.time()
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        set_gap(ser, gap)
        with open(out_path, "w") as f:
            f.write("input_u16,r0_out\n")
            x = 0
            while x <= 0xFFFF:
                end = min(x + CHUNK - 1, 0xFFFF)
                vals, desync = dump_range(ser, x, end, timeout=CHUNK * 0.05 + 60)
                for i, v in enumerate(vals):
                    f.write(f"0x{x + i:04X},0x{v:08X}\n")
                f.flush()
                got = len(vals)
                print(f"chunk 0x{x:04X}-0x{end:04X}: {got} values"
                      + (f", DESYNC at 0x{desync:X}" if desync is not None else ""),
                      flush=True)
                if desync is not None or got != end - x + 1:
                    # trust only what we wrote; resume after the last good value
                    if not recover(ser):
                        print("recovery FAILED — aborting"); return
                    set_gap(ser, gap)
                x += got
                if desync is None and got == 0:
                    print("no progress — aborting"); return
        set_gap(ser, 2000)
    print(f"done -> {out_path} in {(time.time()-t_start)/60:.1f} min", flush=True)

if __name__ == "__main__":
    if sys.argv[1] == "test":
        cmd_test()
    elif sys.argv[1] == "full":
        cmd_full(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 500)
