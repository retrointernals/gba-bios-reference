#!/usr/bin/env python3
"""Phase 3: decompressor anomaly tests (TODO 3 remainder).

Destination is pre-filled with 0xEE sentinels (sent as payload), so the
readback shows exactly which bytes each SWI wrote. Readback covers 66 words
(264 bytes) to catch overshoot past a 256-byte output.

Tests: odd output length (WRAM control + VRAM variants + Diff16), wrong type
nibble, Huffman non-multiple-of-4 output, Huffman/BitUnPack size 0, and
BIOS-source guards for CpuFastSet/BitUnPack.
"""
import re, sys, time, csv, struct
import serial
from gen_vectors import (target_mixed, target_huff, enc_lz77, enc_rle,
                         enc_huff4, enc_diff8, enc_diff16)

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200
REPS = 3
SENT = 0xEE
OUTW = 66   # readback words (264 bytes)

RESP_RE = re.compile(
    r"r0=0x([0-9A-Fa-f]+) r1=0x([0-9A-Fa-f]+) r2=0x([0-9A-Fa-f]+) r3=0x([0-9A-Fa-f]+)\s+cycles=(\d+) \(raw (\d+)\)")

def send(ser, line, quiet=0.8, timeout=25.0):
    ser.write((line + "\n").encode()); ser.flush()
    buf = ""
    deadline = time.time() + timeout
    last = time.time()
    while time.time() < deadline:
        chunk = ser.read(4096)
        if chunk:
            buf += chunk.decode(errors="replace"); last = time.time()
        elif buf and time.time() - last > quiet:
            break
    return buf.strip()

def pong_of(resp):
    m = re.search(r"pong: 0x([0-9A-Fa-f]+)", resp)
    return int(m.group(1), 16) if m else None

def settle(ser, tries=8):
    for i in range(tries):
        v = 0x33000000 | (i << 16) | 0xF00D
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

def to_words(b):
    b = b + b"\x00" * (-len(b) % 4)
    return list(struct.unpack("<%dI" % (len(b) // 4), b))

def load_words(ser, words):
    for i in range(0, len(words), 8):
        cmd = "load %d %s" % (i, " ".join("0x%X" % w for w in words[i:i + 8]))
        if "loaded" not in send(ser, cmd, quiet=0.2, timeout=5):
            return False
    return True

def parse_out(resp, n):
    words = []
    for m in re.finditer(r"out\[\d+\]:((?: 0x[0-9A-Fa-f]+)+)", resp):
        words += [int(x, 16) for x in m.group(1).split()]
    return words[:n]

def set_type_nibble(stream, nib):
    return bytes([(stream[0] & 0x0F) | (nib << 4)]) + stream[1:]

def expected_buf(written):   # dict index->byte over 264-byte sentinel field
    buf = bytearray([SENT]) * 0
    buf = bytearray([SENT] * (OUTW * 4))
    for i, b in written.items():
        buf[i] = b
    return bytes(buf)

def build_tests():
    D = target_mixed()
    DH = target_huff()
    D255 = D[:255]
    tests = []

    def exp_bytes(data, upto=None):
        return {i: b for i, b in enumerate(data if upto is None else data[:upto])}

    # --- A. odd output length (size 255) ---
    lz_odd = enc_lz77(D255, allow_ref=False)   # literal-only: VRAM-safe
    tests.append(("lz77w_odd255", 0x11, lz_odd, None, exp_bytes(D255)))
    tests.append(("lz77v_odd255", 0x12, lz_odd, None, exp_bytes(D255, 254)))
    rle_odd = enc_rle(D255)
    tests.append(("rlew_odd255", 0x14, rle_odd, None, exp_bytes(D255)))
    tests.append(("rlev_odd255", 0x15, rle_odd, None, exp_bytes(D255, 254)))
    d8_odd = enc_diff8(D255)
    tests.append(("diff8w_odd255", 0x16, d8_odd, None, exp_bytes(D255)))
    tests.append(("diff8v_odd255", 0x17, d8_odd, None, exp_bytes(D255, 254)))
    # Diff16 with odd size: stream data padded; observe halfword behavior.
    d16_odd = enc_diff16(D[:256])              # valid 256B stream
    d16_odd = struct.pack("<I", 0x82 | (255 << 8)) + d16_odd[4:]  # declare 255
    tests.append(("diff16_odd255", 0x18, d16_odd, None, "observe"))

    # --- B. wrong type nibble ---
    lz = enc_lz77(D)
    tests.append(("lz77w_type0", 0x11, set_type_nibble(lz, 0x0), None, exp_bytes(D)))
    tests.append(("lz77w_typeF", 0x11, set_type_nibble(lz, 0xF), None, exp_bytes(D)))
    rle = enc_rle(D)
    tests.append(("rlew_type1", 0x14, set_type_nibble(rle, 0x1), None, exp_bytes(D)))
    d8 = enc_diff8(D)
    tests.append(("diff8w_type0", 0x16, set_type_nibble(d8, 0x0), None, exp_bytes(D)))

    # --- C. Huffman ---
    huf = enc_huff4(DH)   # bitstream encodes all 256 symbols
    for size in (253, 254):
        h = struct.pack("<I", 0x28 | (size << 8)) + huf[4:]
        tests.append((f"huff8_size{size}", 0x13, h, None, "observe"))
    h0 = struct.pack("<I", 0x28) + huf[4:]
    tests.append(("huff8_size0", 0x13, h0, None, exp_bytes(b"")))

    # --- D. BitUnPack len 0 ---
    info0 = struct.pack("<HBBI", 0, 1, 8, 0)
    tests.append(("bitunpack_len0", 0x10, bytes(32), info0, exp_bytes(b"")))

    return tests

def main(out_csv):
    tests = build_tests()
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        if not settle(ser):
            print("cannot settle"); sys.exit(1)
        print(send(ser, "cal"), flush=True)
        fh = open(out_csv, "w", newline="")
        w = csv.writer(fh)
        w.writerow(["swi", "label", "src_bytes", "verify", "net_cycles_runs", "note"])

        for name, swi, src, info, expect in tests:
            payload = [0xEEEEEEEE] * 64
            if info is not None:
                payload += to_words(info + b"\x00" * 8)[:4] + to_words(src)
                r0, r1, r2 = 0x110, 0, 0x100
                regf = 0b0111
            else:
                payload += to_words(src)
                r0, r1, r2 = 0x100, 0, 0
                regf = 0b0011
            flags = regf | (OUTW << 8)
            if not load_words(ser, payload):
                print("load failed"); return
            cmd = (f"swix {swi} 0x{r0:X} 0x{r1:X} 0x{r2:X} 0x0 0x{flags:X} {len(payload)}")
            cycles, verify, note = [], "-", ""
            for rep in range(REPS):
                resp = send(ser, cmd)
                m = RESP_RE.search(resp)
                if not m:
                    if not recover(ser):
                        print(f"ABORT at {name}"); return
                    resp = send(ser, cmd)
                    m = RESP_RE.search(resp)
                    if not m:
                        break
                cycles.append(int(m.group(5)))
                got_w = parse_out(resp, OUTW)
                got = b"".join(struct.pack("<I", x) for x in got_w)
                if expect == "observe":
                    if rep == 0:
                        # report last 16 bytes around the boundary + overshoot
                        note = "tail[248:264]=" + got[248:264].hex()
                        verify = "observed"
                else:
                    # only bytes 0..255 are destination; 256.. is the source area
                    exp = expected_buf(expect)[:256]
                    got_dst = got[:256]
                    verify = "OK" if got_dst == exp else "MISMATCH"
                    if verify == "MISMATCH" and rep == 0:
                        for i in range(len(exp)):
                            if got_dst[i] != exp[i]:
                                note = f"first diff @byte {i}: got {got[i]:02X} exp {exp[i]:02X}"
                                break
            cyc = ";".join(map(str, cycles))
            print(f"{'OK  ' if verify in ('OK','observed') else 'BAD '} {name:16s} "
                  f"swi=0x{swi:02X} verify={verify} cycles={cyc} {note}", flush=True)
            w.writerow([f"0x{swi:02X}", name, len(src), verify, cyc, note])
            fh.flush()

        # --- E. BIOS-source guards (absolute r0 = 0x100, dst sentinel) ---
        for name, swi, r2v in (("cpufastset_bios_guard", 0x0C, 8),
                               ("cpuset_bios_guard_ctl", 0x0B, 4)):
            payload = [0xEEEEEEEE] * 64
            load_words(ser, payload)
            flags = 0b0010 | (8 << 8)   # only r1 scratch-relative; readback 8 words
            resp = send(ser, f"swix {swi} 0x100 0x0 0x{r2v:X} 0x0 0x{flags:X} 64")
            m = RESP_RE.search(resp)
            got = parse_out(resp, 8)
            intact = all(x == 0xEEEEEEEE for x in got)
            print(f"{name}: cycles={m.group(5) if m else '?'} dst_intact={intact}",
                  flush=True)
            w.writerow([f"0x{swi:02X}", name, 0, "intact" if intact else "WRITTEN",
                        m.group(5) if m else "", ""])
        # BitUnPack src in BIOS: info in scratch, src absolute 0x100
        payload = [0xEEEEEEEE] * 64 + to_words(struct.pack("<HBBI", 32, 1, 8, 0) + b"\x00" * 8)[:4]
        load_words(ser, payload)
        flags = 0b0110 | (8 << 8)   # r1, r2 scratch-relative; r0 absolute
        resp = send(ser, f"swix 0x10 0x100 0x0 0x100 0x0 0x{flags:X} {len(payload)}")
        m = RESP_RE.search(resp)
        got = parse_out(resp, 8)
        intact = all(x == 0xEEEEEEEE for x in got)
        print(f"bitunpack_bios_guard: cycles={m.group(5) if m else '?'} dst_intact={intact}",
              flush=True)
        w.writerow(["0x10", "bitunpack_bios_guard", 0,
                    "intact" if intact else "WRITTEN", m.group(5) if m else "", ""])
        fh.close()
    print("done ->", out_csv)

if __name__ == "__main__":
    main(sys.argv[1])
