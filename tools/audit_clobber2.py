#!/usr/bin/env python3
"""Clobbered-register audit over all non-blacklisted SWIs (TODO 4).

Uses the worker's CMD_EXEC_SWI_REGS (`swir`): r4-r12 hold canaries
0xC4C4C4C4..0xCCCCCCCC across the SWI; readback returns r0-r12 after +
CPSR before/after. A register is "clobbered" if it differs from its canary.
"""
import re, sys, time, csv, struct
import serial
from gen_vectors import target_mixed, target_huff, enc_lz77, enc_rle, enc_huff4, enc_diff8, enc_diff16

PORT = "/dev/cu.usbmodem1101"
BAUD = 115200

SCR  = 0x02010000
SRC  = 0x02011000   # garbage source for data-independent pointer SWIs
DST  = 0x02012000
MPI  = 0x02013000
MPT  = 0x02013800
SONG = 0x02014000

CANARY = {i: 0xC4C4C4C4 + 0x01010101 * (i - 4) for i in range(4, 13)}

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
        v = 0x44000000 | (i << 16) | 0xAAAA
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

def parse_out(resp, n=15):
    words = []
    for m in re.finditer(r"out\[\d+\]:((?: 0x[0-9A-Fa-f]+)+)", resp):
        words += [int(x, 16) for x in m.group(1).split()]
    return words[:n]

C0, C1, C2, C3 = 0xC0C0C0C0, 0xC1C1C1C1, 0xC2C2C2C2, 0xC3C3C3C3

# (label, swi, r0..r3, regf, payload_bytes(or None), post_vsyncoff)
def build_tests():
    D = target_mixed(); DH = target_huff()
    T = []
    T.append(("noop_baseline", 0x2B, (C0, C1, C2, C3), 0, None, False))
    T.append(("Div 100/7",     0x06, (100, 7, C2, C3), 0, None, False))
    T.append(("Div -100/7",    0x06, (0xFFFFFF9C, 7, C2, C3), 0, None, False))
    T.append(("DivArm 7,100",  0x07, (7, 100, C2, C3), 0, None, False))
    T.append(("Sqrt",          0x08, (0x100000, C1, C2, C3), 0, None, False))
    T.append(("ArcTan",        0x09, (0x1000, C1, C2, C3), 0, None, False))
    T.append(("ArcTan2 gen",   0x0A, (0x1000, 0x3000, C2, C3), 0, None, False))
    T.append(("ArcTan2 axis",  0x0A, (0, 0x4000, C2, C3), 0, None, False))
    T.append(("CpuSet cp16",   0x0B, (SRC, DST, 4, C3), 0, None, False))
    T.append(("CpuSet fill32", 0x0B, (SRC, DST, 4 | (1 << 24) | (1 << 26), C3), 0, None, False))
    T.append(("CpuFastSet",    0x0C, (SRC, DST, 8, C3), 0, None, False))
    T.append(("GetBiosChecksum", 0x0D, (C0, C1, C2, C3), 0, None, False))
    T.append(("BgAffineSet",   0x0E, (SRC, DST, 1, C3), 0, None, False))
    T.append(("ObjAffineSet",  0x0F, (SRC, DST, 1, 2), 0, None, False))
    # BitUnPack: info @scratch+0 (words 0-1), src @scratch+16
    bu_src = bytes([(i * 37) & 0xFF for i in range(32)])
    bu_pay = struct.pack("<HBBI", 32, 1, 8, 0) + b"\x00" * 8 + bu_src
    T.append(("BitUnPack",     0x10, (16, DST, 0, C3), 0b0101, bu_pay, False))
    T.append(("LZ77Wram",      0x11, (0, DST, C2, C3), 0b0001, enc_lz77(D), False))
    T.append(("LZ77Vram",      0x12, (0, DST, C2, C3), 0b0001, enc_lz77(D), False))
    T.append(("HuffUnComp",    0x13, (0, DST, C2, C3), 0b0001, enc_huff4(DH), False))
    T.append(("RLUnCompWram",  0x14, (0, DST, C2, C3), 0b0001, enc_rle(D), False))
    T.append(("RLUnCompVram",  0x15, (0, DST, C2, C3), 0b0001, enc_rle(D), False))
    T.append(("Diff8bitWram",  0x16, (0, DST, C2, C3), 0b0001, enc_diff8(D), False))
    T.append(("Diff8bitVram",  0x17, (0, DST, C2, C3), 0b0001, enc_diff8(D), False))
    T.append(("Diff16bit",     0x18, (0, DST, C2, C3), 0b0001, enc_diff16(D), False))
    # sound block — DMA-off discipline
    T.append(("SoundDriverInit",  0x1A, (SRC, C1, C2, C3), 0, None, True))
    T.append(("SoundVsyncOff",    0x28, (C0, C1, C2, C3), 0, None, False))
    T.append(("SoundDriverMode",  0x1B, (0, C1, C2, C3), 0, None, False))
    T.append(("SoundDriverMain",  0x1C, (C0, C1, C2, C3), 0, None, False))
    T.append(("SoundDriverVSync", 0x1D, (C0, C1, C2, C3), 0, None, True))
    T.append(("SoundVsyncOn",     0x29, (C0, C1, C2, C3), 0, None, True))
    T.append(("SoundChannelClear",0x1E, (C0, C1, C2, C3), 0, None, False))
    T.append(("MidiKey2Freq",     0x1F, (SRC + 0x400, 60, 0, C3), 0, None, False))
    T.append(("SoundBias 1",      0x19, (1, 0, C2, C3), 0, None, False))
    T.append(("SoundGetJumpList", 0x2A, (DST, C1, C2, C3), 0, None, False))
    T.append(("MPlayOpen",        0x20, (MPI, MPT, 4, C3), 0, None, False))
    T.append(("MPlayStop",        0x22, (MPI, C1, C2, C3), 0, None, False))
    T.append(("MPlayContinue",    0x23, (MPI, C1, C2, C3), 0, None, False))
    T.append(("MPlayStop b",      0x22, (MPI, C1, C2, C3), 0, None, False))
    T.append(("MPlayFadeOut",     0x24, (MPI, 1, C2, C3), 0, None, False))
    T.append(("MPlayStart grbg",  0x21, (MPI, SONG, C2, C3), 0, None, False))
    T.append(("MPlayStop c",      0x22, (MPI, C1, C2, C3), 0, None, False))
    return T

def main(out_csv):
    tests = build_tests()
    with serial.Serial(PORT, BAUD, timeout=0.2) as ser:
        time.sleep(0.3)
        if not settle(ser):
            print("cannot settle"); sys.exit(1)
        print(send(ser, "cal"), flush=True)
        fh = open(out_csv, "w", newline="")
        w = csv.writer(fh)
        w.writerow(["swi", "label", "in_r0", "in_r1", "in_r2", "in_r3"]
                   + [f"out_r{i}" for i in range(13)]
                   + ["cpsr_before", "cpsr_after", "raw_cycles",
                      "clobbered_r4_r12", "cpsr_changed"])
        for label, swi, ins, regf, payload, voff in tests:
            in_words = 0
            if payload is not None:
                pw = to_words(payload)
                if not load_words(ser, pw):
                    print("load failed"); return
                in_words = len(pw)
            flags = regf | (15 << 8)
            cmd = (f"swir {swi} 0x{ins[0]:X} 0x{ins[1]:X} 0x{ins[2]:X} 0x{ins[3]:X} "
                   f"0x{flags:X} {in_words}")
            snap = None
            for attempt in range(2):
                resp = send(ser, cmd)
                m = RESP_RE.search(resp)
                out = parse_out(resp)
                if m and len(out) == 15:
                    snap = (m, out)
                    break
                if not recover(ser):
                    print(f"ABORT at {label}"); return
            if snap is None:
                print(f"FAIL {label}"); continue
            m, out = snap
            regs = out[0:13]
            cpsr_b, cpsr_a = out[13], out[14]
            clob = [f"r{i}" for i in range(4, 13) if regs[i] != CANARY[i]]
            cpsr_chg = "same" if cpsr_b == cpsr_a else f"0x{cpsr_b:08X}->0x{cpsr_a:08X}"
            print(f"{label:18s} swi=0x{swi:02X} clobbered[r4-r12]={clob or 'none'} "
                  f"cpsr={cpsr_chg} r12=0x{regs[12]:X}", flush=True)
            w.writerow([f"0x{swi:02X}", label]
                       + [f"0x{v:X}" for v in ins]
                       + [f"0x{v:X}" for v in regs]
                       + [f"0x{cpsr_b:X}", f"0x{cpsr_a:X}", m.group(6),
                          ";".join(clob), cpsr_chg])
            fh.flush()
            if voff:
                send(ser, "swi 0x28 0 0 0 0")   # stop PCM DMA before next step
        fh.close()
    print("done ->", out_csv)

if __name__ == "__main__":
    main(sys.argv[1])
