#!/usr/bin/env python3
"""Generate BIOS decompression test vectors + self-test with local decoders.

Emits vectors.py with a dict: name -> {swi, src(bytes), expect(bytes), regs...}.
"""
import struct

def target_mixed():
    # 256 bytes: alternating 8-byte runs and 8 varied bytes — exercises both
    # literal and run/backref paths of RLE and LZ77.
    out = bytearray()
    for i in range(16):
        out += bytes([0x10 + i]) * 8
        out += bytes([(i * 16 + j * 3) & 0xFF for j in range(8)])
    assert len(out) == 256
    return bytes(out)

def target_huff():
    syms = [0x00, 0x55, 0xAA, 0xFF]
    return bytes(syms[(i * 7 + 3) % 4] for i in range(256))

# ---------------- encoders ----------------

def enc_lz77(data, allow_ref=True):
    out = bytearray(struct.pack("<I", 0x10 | (len(data) << 8)))
    i = 0
    while i < len(data):
        flags = 0
        blk = bytearray()
        for b in range(8):
            if i >= len(data):
                break
            best_len, best_disp = 0, 0
            if allow_ref:
                lo = max(0, i - 0x1000)
                for j in range(lo, i):
                    l = 0
                    while (l < 18 and i + l < len(data)
                           and data[j + ((l) % (i - j))] == data[i + l]):
                        l += 1
                    if l >= 3 and l > best_len:
                        best_len, best_disp = l, i - j
            if best_len >= 3:
                flags |= 0x80 >> b
                v = ((best_len - 3) << 4) | ((best_disp - 1) >> 8)
                blk += bytes([v, (best_disp - 1) & 0xFF])
                i += best_len
            else:
                blk.append(data[i]); i += 1
        out.append(flags); out += blk
    while len(out) % 4:
        out.append(0)
    return bytes(out)

def dec_lz77(src):
    size = struct.unpack("<I", src[:4])[0] >> 8
    out = bytearray(); i = 4
    while len(out) < size:
        flags = src[i]; i += 1
        for b in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> b):
                v = (src[i] << 8) | src[i + 1]; i += 2
                l = ((v >> 12) & 0xF) + 3
                disp = (v & 0xFFF) + 1
                for _ in range(l):
                    out.append(out[-disp])
            else:
                out.append(src[i]); i += 1
    return bytes(out[:size])

def enc_rle(data):
    out = bytearray(struct.pack("<I", 0x30 | (len(data) << 8)))
    i = 0
    while i < len(data):
        run = 1
        while i + run < len(data) and data[i + run] == data[i] and run < 130:
            run += 1
        if run >= 3:
            out += bytes([0x80 | (run - 3), data[i]]); i += run
        else:
            j = i
            lit = bytearray()
            while j < len(data) and len(lit) < 128:
                r = 1
                while j + r < len(data) and data[j + r] == data[j] and r < 3:
                    r += 1
                if r >= 3 and (j + r >= len(data) or True):
                    # check real run length
                    rr = r
                    while j + rr < len(data) and data[j + rr] == data[j]:
                        rr += 1
                    if rr >= 3:
                        break
                lit.append(data[j]); j += 1
            out += bytes([len(lit) - 1]) + lit; i = j
    while len(out) % 4:
        out.append(0)
    return bytes(out)

def dec_rle(src):
    size = struct.unpack("<I", src[:4])[0] >> 8
    out = bytearray(); i = 4
    while len(out) < size:
        f = src[i]; i += 1
        if f & 0x80:
            out += bytes([src[i]]) * ((f & 0x7F) + 3); i += 1
        else:
            n = (f & 0x7F) + 1
            out += src[i:i + n]; i += n
    return bytes(out[:size])

def enc_huff4(data):
    # fixed balanced tree for exactly 4 symbols (2-bit codes), 8-bit data mode
    syms = sorted(set(data))
    assert len(syms) == 4
    code = {s: i for i, s in enumerate(syms)}   # 2-bit code, bit1 = first branch
    hdr = struct.pack("<I", 0x28 | (len(data) << 8))
    tree = bytes([3,          # tree size byte: ((tree table incl. this byte)/2)-1 = 8/2-1
                  0x00,       # root @5: children @6,7 (internal)
                  0xC0,       # node0 @6: children @8,9 both leaves
                  0xC1,       # node1 @7: children @10,11 both leaves
                  syms[0], syms[1], syms[2], syms[3]])
    bits = []
    for b in data:
        c = code[b]
        bits.append((c >> 1) & 1)   # first branch choice
        bits.append(c & 1)
    words = bytearray()
    for w0 in range(0, len(bits), 32):
        w = 0
        for k, bit in enumerate(bits[w0:w0 + 32]):
            w |= bit << (31 - k)
        words += struct.pack("<I", w)
    return hdr + tree + bytes(words)

def dec_huff(src):
    hdr = struct.unpack("<I", src[:4])[0]
    dbits = hdr & 0xF
    size = hdr >> 8
    tsize = src[4]
    stream_off = 4 + (tsize + 1) * 2
    out = bytearray()
    node = 5
    node_val = src[5]
    wi = stream_off
    done = False
    while not done:
        w = struct.unpack("<I", src[wi:wi + 4])[0]; wi += 4
        for k in range(31, -1, -1):
            bit = (w >> k) & 1
            child = (node & ~1) + ((node_val & 0x3F) * 2) + 2
            leaf = (node_val & (0x40 if bit else 0x80)) != 0
            node = child + bit
            node_val = src[node]
            if leaf:
                out.append(node_val)
                if len(out) >= size:
                    done = True
                    break
                node = 5
                node_val = src[5]
    return bytes(out[:size])

def enc_diff8(data):
    out = bytearray(struct.pack("<I", 0x81 | (len(data) << 8)))
    prev = 0
    for i, b in enumerate(data):
        out.append(b if i == 0 else (b - prev) & 0xFF)
        prev = b
    while len(out) % 4:
        out.append(0)
    return bytes(out)

def enc_diff16(data):
    assert len(data) % 2 == 0
    hw = struct.unpack("<%dH" % (len(data) // 2), data)
    out = bytearray(struct.pack("<I", 0x82 | (len(data) << 8)))
    prev = 0
    for i, h in enumerate(hw):
        out += struct.pack("<H", h if i == 0 else (h - prev) & 0xFFFF)
        prev = h
    while len(out) % 4:
        out.append(0)
    return bytes(out)

def dec_diff8(src):
    size = struct.unpack("<I", src[:4])[0] >> 8
    out = bytearray()
    acc = 0
    for i in range(size):
        acc = (acc + src[4 + i]) & 0xFF if i else src[4]
        out.append(acc)
    return bytes(out)

def dec_diff16(src):
    size = struct.unpack("<I", src[:4])[0] >> 8
    out = bytearray()
    acc = 0
    for i in range(size // 2):
        v = struct.unpack("<H", src[4 + 2 * i:6 + 2 * i])[0]
        acc = (acc + v) & 0xFFFF if i else v
        out += struct.pack("<H", acc)
    return bytes(out)

def bitunpack_1to8(src_bytes):
    out = bytearray()
    for b in src_bytes:
        for k in range(8):
            out.append((b >> k) & 1)   # LSB-first within each source byte
    return bytes(out)

def main():
    D = target_mixed()
    DH = target_huff()

    vec = {}
    lz_mixed = enc_lz77(D)
    assert dec_lz77(lz_mixed) == D, "lz77 mixed self-test"
    lz_lit = enc_lz77(D, allow_ref=False)
    assert dec_lz77(lz_lit) == D
    lz_lit64 = enc_lz77(D[:64], allow_ref=False)
    assert dec_lz77(lz_lit64) == D[:64]
    rle = enc_rle(D)
    assert dec_rle(rle) == D, "rle mixed self-test"
    huf = enc_huff4(DH)
    assert dec_huff(huf) == DH, "huffman self-test"
    d8 = enc_diff8(D)
    assert dec_diff8(d8) == D
    d16 = enc_diff16(D)
    assert dec_diff16(d16) == D

    bu_src = bytes([(i * 37) & 0xFF for i in range(32)])
    bu_expect = bitunpack_1to8(bu_src)

    vec["lz77_mixed_256"]  = dict(swi=0x11, src=lz_mixed, expect=D)
    vec["lz77v_mixed_256"] = dict(swi=0x12, src=lz_mixed, expect=D)
    vec["lz77_lit_256"]    = dict(swi=0x11, src=lz_lit, expect=D)
    vec["lz77_lit_64"]     = dict(swi=0x11, src=lz_lit64, expect=D[:64])
    vec["rle_mixed_256"]   = dict(swi=0x14, src=rle, expect=D)
    vec["rlev_mixed_256"]  = dict(swi=0x15, src=rle, expect=D)
    vec["huff8_256"]       = dict(swi=0x13, src=huf, expect=DH)
    vec["diff8_256"]       = dict(swi=0x16, src=d8, expect=D)
    vec["diff8v_256"]      = dict(swi=0x17, src=d8, expect=D)
    vec["diff16_256"]      = dict(swi=0x18, src=d16, expect=D)
    vec["bitunpack_1to8"]  = dict(swi=0x10, src=bu_src, expect=bu_expect,
                                  info=struct.pack("<HBBI", len(bu_src), 1, 8, 0))
    # zero-size headers: base overhead of each decompressor's setup path
    vec["lz77_size0"]  = dict(swi=0x11, src=struct.pack("<I", 0x10), expect=b"")
    vec["rle_size0"]   = dict(swi=0x14, src=struct.pack("<I", 0x30), expect=b"")
    vec["diff8_size0"] = dict(swi=0x16, src=struct.pack("<I", 0x81), expect=b"")

    with open("vectors.py", "w") as f:
        f.write("VECTORS = {\n")
        for name, v in vec.items():
            f.write(f"  {name!r}: {{'swi': {v['swi']}, 'src': {bytes(v['src'])!r}, "
                    f"'expect': {bytes(v['expect'])!r}")
            if "info" in v:
                f.write(f", 'info': {bytes(v['info'])!r}")
            f.write("},\n")
        f.write("}\n")
    for name, v in vec.items():
        print(f"{name:18s} swi=0x{v['swi']:02X} src={len(v['src']):4d}B "
              f"expect={len(v['expect']):3d}B")
    print("self-tests passed -> vectors.py")

if __name__ == "__main__":
    main()
