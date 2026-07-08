#include <Arduino.h>
#include "multiboot.h"
#include "gba_link.h"

static inline uint16_t img16(const uint8_t *p, uint32_t off, uint32_t len) {
    uint8_t b0 = (off     < len) ? p[off]     : 0;
    uint8_t b1 = (off + 1 < len) ? p[off + 1] : 0;
    return (uint16_t)(b0 | (b1 << 8));
}
static inline uint32_t img32(const uint8_t *p, uint32_t off, uint32_t len) {
    return (uint32_t)img16(p, off, len) | ((uint32_t)img16(p, off + 2, len) << 16);
}

static inline uint16_t xfer16(uint16_t v) { return (uint16_t)gba_xfer16(v); }

// Single-client NORMAL-mode multiboot. Every exchange is 32-bit; a 16-bit
// command's reply arrives in the high half (gba_xfer16 handles that). The
// sequence and cipher/CRC constants are hardware-verified (normal-mode key
// 0x43202F2F, CRC init 0xC387 / poly 0xC37B, seed/CRC derivation per GBATEK).
MultibootResult gba_multiboot(const uint8_t *image, uint32_t length) {
    MultibootResult res = { false, 0, 0, 0 };
    if (length < 0xC0 || (length & 3)) { res.fail_stage = -1; return res; }
    uint32_t file_len = length;
    uint16_t r; uint32_t tries;

    // --- Phase 1: recognition. Need 0x720x fifteen times, then 0x6100|xy. ---
    uint16_t xy = 0; int count = 0; tries = 0;
    while (count < 15) {
        r = xfer16(0x6200);
        if ((r & 0xFFF0) == 0x7200) { xy = r & 0xF; count++; continue; }
        if (++tries > 40000) { res.fail_stage = 1; return res; }
        delay(62);   // ~1/16 s
    }
    r = xfer16(0x6100 | xy);
    if ((r & 0xFFF0) != 0x7200) { res.fail_stage = 1; return res; }

    // --- Phase 2: header, 0xC0 bytes as 96 halfwords ---
    for (uint32_t i = 0; i < 0xC0; i += 2) xfer16(img16(image, i, length));
    xfer16(0x6200);
    r = xfer16(0x6200 | xy);
    if (r != (0x7200 | xy)) { res.fail_stage = 2; return res; }

    // --- Phase 3: palette / client-data, then handshake ---
    const uint8_t pp = 0xD1;
    uint8_t cc = 0; tries = 0;
    while (true) {
        r = xfer16(0x6300 | pp);
        if ((r & 0xFF00) == 0x7300) { cc = r & 0xFF; break; }
        if (++tries > 40000) { res.fail_stage = 3; return res; }
    }
    uint8_t hh = (uint8_t)((cc + 0x11 + 0xFF + 0xFF) & 0xFF);
    r = xfer16(0x6400 | hh);
    if ((r & 0xFF00) != 0x7300) { res.fail_stage = 3; return res; }
    delay(62);

    // --- Phase 4: length; reply gives rr for the final CRC value ff ---
    uint16_t size_calc = (uint16_t)((((file_len - 0xC0) / 4) - 0x34) & 0xFFFF);
    r = xfer16(size_calc);
    if ((r & 0xFF00) != 0x7300) { res.fail_stage = 4; return res; }
    uint8_t rr = r & 0xFF;

    // --- Phase 5: encrypted payload (32-bit exchanges) ---
    uint32_t c = 0xC387u;
    const uint32_t x = 0xC37Bu;
    const uint32_t k = 0x43202F2Fu;
    uint32_t m  = 0xFFFF0000u | ((uint32_t)cc << 8) | pp;   // encryption seed
    uint32_t ff = 0xFFFF0000u | ((uint32_t)rr << 8) | hh;   // final CRC value
    for (uint32_t ptr = 0xC0; ptr < file_len; ptr += 4) {
        uint32_t data = img32(image, ptr, length);
        c ^= data;
        for (int b = 0; b < 32; b++) { uint32_t carry = c & 1u; c >>= 1; if (carry) c ^= x; }
        m = 0x6F646573u * m + 1u;
        uint32_t sub_val = (uint32_t)(0xFE000000u - ptr);   // -(0x02000000 + ptr)
        gba_xfer32(data ^ sub_val ^ m ^ k);
    }

    // --- Final CRC: fold ff, clock 32 more bits ---
    c ^= ff;
    for (int b = 0; b < 32; b++) { uint32_t carry = c & 1u; c >>= 1; if (carry) c ^= x; }
    res.host_crc = (uint16_t)c;

    // --- Phase 6: end handshake ---
    xfer16(0x0065);                     // slave echoes file_len
    tries = 0;
    while ((xfer16(0x0065) & 0xFFFF) != 0x0075) {
        if (++tries > 40000) { res.fail_stage = 6; return res; }
    }
    xfer16(0x0066);                     // expect 0x0075
    r = xfer16((uint16_t)c);            // exchange CRC; slave echoes it if matched
    res.slave_crc = r;
    res.ok = ((r & 0xFFFF) == (c & 0xFFFF));
    res.fail_stage = res.ok ? 0 : 6;
    return res;
}
