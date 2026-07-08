// GBA BIOS reference — Arduino host.
//
// Boots the worker ROM onto a real GBA over the link cable, then exposes a small
// USB-serial console to run BIOS SWIs and read back their register results and
// cycle counts. Portable across Arduino-compatible 3.3 V boards; set the pins in
// gba_link.h (defaults target the Raspberry Pi Pico: SC=GP2, SI=GP3, SO=GP4).
//
// Console commands (type over the USB serial monitor, 115200 baud):
//   boot                            upload the worker image and synchronise
//   sync                            re-synchronise with an already-booted worker
//   cal                             measure timing-harness overhead (baseline cycles)
//   ping <n>                        echo test (worker returns n)
//   swi <num> <r0> <r1> <r2> <r3>   run a BIOS SWI (values accept 0x.. or decimal)
//   load <idx> <w0> [w1 ...]        stage payload words into the host-side buffer
//   swix <num> <r0> <r1> <r2> <r3> <flags> <in_words>
//                                   run a SWI with scratch payload: sends in_words
//                                   staged words to the worker scratch buffer first;
//                                   flags = REGF_R*_SCRATCH bits | (out_words << 8),
//                                   readback words are printed as hex
//   help
//
// Blacklisted (halt/reset) SWIs are refused by the worker; see worker/README.md.

#include <Arduino.h>
#include "gba_link.h"
#include "protocol.h"
#include "multiboot.h"
#include "worker_image.h"

#ifndef WORKER_EXEC_DELAY_MS
#define WORKER_EXEC_DELAY_MS 10   // idle wait for the worker to finish an SWI
#endif

// Runtime override for the exec delay (host `execdelay` command) — fixture SWIs
// like VBlankIntrWait can sleep for a whole frame (~17 ms) before responding.
static uint32_t g_exec_delay_ms = WORKER_EXEC_DELAY_MS;

static uint32_t g_cal_cycles = 0;   // harness overhead baseline (from `cal`)
static bool     g_booted     = false;

// Staging buffer for `load`/`swix` scratch payloads and readback.
#define PAYLOAD_MAX_WORDS 1024
static uint32_t g_payload[PAYLOAD_MAX_WORDS];
static uint32_t g_readback[PAYLOAD_MAX_WORDS];

// ---- worker command layer (32-bit exchanges, host is master) ---------------

struct SwiResult { uint32_t magic, status, r[4], cycles; };

// The worker presents WORKER_READY until it receives HOST_HELLO. Poll until it
// answers; the first few exchanges after boot are junk while it starts up.
static bool worker_sync() {
    for (int i = 0; i < 400; i++) {
        if (gba_xfer32(HOST_HELLO) == WORKER_READY) return true;
        delay(2);
    }
    return false;
}

static SwiResult worker_exec(uint32_t opcode, uint32_t swi, const uint32_t in[4],
                             uint32_t flags, uint32_t in_words,
                             const uint32_t *in_buf, uint32_t *out_buf,
                             uint32_t exec_delay_ms = WORKER_EXEC_DELAY_MS) {
    uint32_t f[FRAME_WORDS] = { opcode, swi, in[0], in[1], in[2], in[3],
                               flags, in_words };
    for (int i = 0; i < FRAME_WORDS; i++) gba_xfer32(f[i]);
    for (uint32_t i = 0; i < in_words; i++) gba_xfer32(in_buf ? in_buf[i] : 0);

    // The worker runs the SWI without clocking the link. Stay idle long enough for
    // it to finish and arm its response, so the first poll exchange lands on an
    // already-waiting transfer (a partial clock mid-arm would desync the bits).
    // 10 ms covers the slowest current SWI (GetBiosChecksum ~4 ms); raise it if a
    // future SWI runs longer. Batch dumps of fast SWIs pass a shorter delay.
    delay(exec_delay_ms);

    // Resync: poll (acking with HOST_ACK) until the worker announces RESP_MAGIC.
    SwiResult sr = { 0, 0, { 0, 0, 0, 0 }, 0 };
    bool got = false;
    for (int i = 0; i < 4000; i++) {
        if (gba_xfer32(HOST_ACK) == RESP_MAGIC) { got = true; break; }
    }
    if (!got) return sr;   // magic stays 0 -> caller reports desync

    // Read the 7-word body: status, r0-r3, cycles, out_words.
    uint32_t body[FRAME_WORDS - 1];
    for (int i = 0; i < FRAME_WORDS - 1; i++) body[i] = gba_xfer32(0);
    uint32_t out_words = body[6];
    for (uint32_t i = 0; i < out_words; i++) {
        uint32_t w = gba_xfer32(0);
        if (out_buf) out_buf[i] = w;
    }
    sr.magic  = RESP_MAGIC;
    sr.status = body[0];
    sr.r[0] = body[1]; sr.r[1] = body[2]; sr.r[2] = body[3]; sr.r[3] = body[4];
    sr.cycles = body[5];
    return sr;
}

// ---- console ---------------------------------------------------------------

static void do_boot() {
    Serial.println(F("Uploading worker image via multiboot..."));
    MultibootResult mb = gba_multiboot(worker_image, worker_image_len);
    if (!mb.ok) {
        Serial.print(F("  multiboot FAILED at stage ")); Serial.print(mb.fail_stage);
        Serial.print(F(" (host_crc=0x")); Serial.print(mb.host_crc, HEX);
        Serial.print(F(" slave_crc=0x")); Serial.print(mb.slave_crc, HEX);
        Serial.println(F(")"));
        g_booted = false;
        return;
    }
    Serial.println(F("  multiboot OK"));
    delay(500);  // let the worker boot and reach its handshake loop
    g_booted = worker_sync();
    Serial.println(g_booted ? F("  handshake OK") : F("  handshake FAILED"));
}

static void do_cal() {
    uint32_t in[4] = { 0, 0, 0, 0 };
    SwiResult r = worker_exec(CMD_CALIBRATE, 0, in, 0, 0, nullptr, nullptr);
    g_cal_cycles = r.cycles;
    Serial.print(F("calibration baseline = ")); Serial.print(g_cal_cycles);
    Serial.println(F(" cycles (subtracted from SWI timings)"));
}

static uint32_t parse_u32(const char *s) { return (uint32_t)strtoul(s, nullptr, 0); }

static void do_swi(char *args) {
    // args: "<num> <r0> <r1> <r2> <r3>"
    char *tok = strtok(args, " ");
    if (!tok) { Serial.println(F("usage: swi <num> <r0> <r1> <r2> <r3>")); return; }
    uint32_t num = parse_u32(tok);
    uint32_t in[4] = { 0, 0, 0, 0 };
    for (int i = 0; i < 4; i++) {
        tok = strtok(nullptr, " ");
        if (!tok) break;
        in[i] = parse_u32(tok);
    }
    SwiResult r = worker_exec(CMD_EXEC_SWI, num, in, 0, 0, nullptr, nullptr);
    if (r.magic != RESP_MAGIC)      { Serial.println(F("  desync (bad response magic)")); return; }
    if (r.status == ST_BLACKLISTED) { Serial.println(F("  refused: blacklisted SWI")); return; }
    if (r.status == ST_BAD_SWI)     { Serial.println(F("  bad SWI number")); return; }
    if (r.status != ST_OK)          { Serial.print(F("  status=")); Serial.println(r.status); return; }
    uint32_t net = (r.cycles >= g_cal_cycles) ? (r.cycles - g_cal_cycles) : 0;
    Serial.print(F("  r0=0x")); Serial.print(r.r[0], HEX);
    Serial.print(F(" r1=0x"));  Serial.print(r.r[1], HEX);
    Serial.print(F(" r2=0x"));  Serial.print(r.r[2], HEX);
    Serial.print(F(" r3=0x"));  Serial.print(r.r[3], HEX);
    Serial.print(F("  cycles=")); Serial.print(net);
    Serial.print(F(" (raw ")); Serial.print(r.cycles); Serial.println(F(")"));
}

static void do_load(char *args) {
    // args: "<idx> <w0> [w1 ...]" — stage payload words at idx.
    char *tok = strtok(args, " ");
    if (!tok) { Serial.println(F("usage: load <idx> <w0> [w1 ...]")); return; }
    uint32_t idx = parse_u32(tok);
    uint32_t n = 0;
    while ((tok = strtok(nullptr, " ")) != nullptr && idx < PAYLOAD_MAX_WORDS) {
        g_payload[idx++] = parse_u32(tok);
        n++;
    }
    Serial.print(F("  loaded ")); Serial.print(n);
    Serial.print(F(" words, next idx ")); Serial.println(idx);
}

static void do_swix(char *args, uint32_t opcode = CMD_EXEC_SWI) {
    // args: "<num> <r0> <r1> <r2> <r3> <flags> <in_words>"
    uint32_t v[7] = { 0, 0, 0, 0, 0, 0, 0 };
    char *tok = strtok(args, " ");
    int argc = 0;
    while (tok && argc < 7) { v[argc++] = parse_u32(tok); tok = strtok(nullptr, " "); }
    if (argc < 7) { Serial.println(F("usage: swix|swir <num> <r0> <r1> <r2> <r3> <flags> <in_words>")); return; }
    uint32_t num = v[0], flags = v[5], in_words = v[6];
    if (in_words > PAYLOAD_MAX_WORDS) { Serial.println(F("  in_words too large")); return; }
    uint32_t out_words = flags >> 8;
    if (out_words > PAYLOAD_MAX_WORDS) { Serial.println(F("  out_words too large")); return; }
    uint32_t in[4] = { v[1], v[2], v[3], v[4] };
    SwiResult r = worker_exec(opcode, num, in, flags, in_words, g_payload, g_readback,
                              g_exec_delay_ms);
    if (r.magic != RESP_MAGIC)      { Serial.println(F("  desync (bad response magic)")); return; }
    if (r.status == ST_BLACKLISTED) { Serial.println(F("  refused: blacklisted SWI")); return; }
    if (r.status == ST_BAD_SWI)     { Serial.println(F("  bad SWI number")); return; }
    if (r.status != ST_OK)          { Serial.print(F("  status=")); Serial.println(r.status); return; }
    uint32_t net = (r.cycles >= g_cal_cycles) ? (r.cycles - g_cal_cycles) : 0;
    Serial.print(F("  r0=0x")); Serial.print(r.r[0], HEX);
    Serial.print(F(" r1=0x"));  Serial.print(r.r[1], HEX);
    Serial.print(F(" r2=0x"));  Serial.print(r.r[2], HEX);
    Serial.print(F(" r3=0x"));  Serial.print(r.r[3], HEX);
    Serial.print(F("  cycles=")); Serial.print(net);
    Serial.print(F(" (raw ")); Serial.print(r.cycles); Serial.println(F(")"));
    for (uint32_t i = 0; i < out_words; i++) {
        if ((i & 7) == 0) { Serial.print(F("  out[")); Serial.print(i); Serial.print(F("]:")); }
        Serial.print(F(" 0x")); Serial.print(g_readback[i], HEX);
        if ((i & 7) == 7 || i == out_words - 1) Serial.println();
    }
}

// Batch ArcTan dump: run SWI 0x09 for every 16-bit input in [start..end]
// (sign-extended into r0) and print the raw r0 results, 8 hex words per line.
// A short exec delay is safe here (ArcTan is ~100 cycles). On any response
// desync the dump stops with a marker so the driver script can recover+resume.
static void do_atdump(char *args) {
    char *t1 = strtok(args, " ");
    char *t2 = t1 ? strtok(nullptr, " ") : nullptr;
    if (!t2) { Serial.println(F("usage: atdump <start_u16> <end_u16>")); return; }
    uint32_t start = parse_u32(t1) & 0xFFFFu, end = parse_u32(t2) & 0xFFFFu;
    if (end < start) { Serial.println(F("  end < start")); return; }
    Serial.print(F("AT 0x")); Serial.print(start, HEX);
    Serial.print(F(" 0x"));   Serial.println(end, HEX);
    uint32_t col = 0;
    for (uint32_t x = start; x <= end; x++) {
        uint32_t in[4] = { (uint32_t)(int32_t)(int16_t)x, 0, 0, 0 };
        SwiResult r = worker_exec(CMD_EXEC_SWI, 0x09, in, 0, 0, nullptr, nullptr, 1);
        if (r.magic != RESP_MAGIC || r.status != ST_OK) {
            if (col) Serial.println();
            Serial.print(F("DESYNC 0x")); Serial.println(x, HEX);
            return;
        }
        char buf[10];
        snprintf(buf, sizeof(buf), "%08lX", (unsigned long)r.r[0]);
        Serial.print(buf);
        if (++col == 8) { Serial.println(); col = 0; }
        else Serial.print(' ');
    }
    if (col) Serial.println();
    Serial.println(F("DONE"));
}

// Generic batch dump: run one SWI over a k-sweep with a per-mode input mapping,
// printing raw r0 results 8 per line (same wire format as atdump).
//   bdump <swi> <mode> <start_u16> <end_u16> <param_s32>
// modes: 0: r0=sx(k)              1: r0=k*k+param        (sx = sign-extend 16)
//        2: r0=sx(k), r1=sx(k)    3: r0=sx(k), r1=-sx(k)
//        4: r0=sx(k), r1=0        5: r0=0, r1=sx(k)
//        6: r0=sx(k), r1=sx(k)+param
//        7: r0=sx(k)+param, r1=sx(k)
static void do_bdump(char *args) {
    uint32_t v[5];
    int argc = 0;
    for (char *tok = strtok(args, " "); tok && argc < 5; tok = strtok(nullptr, " "))
        v[argc++] = parse_u32(tok);
    if (argc < 5) { Serial.println(F("usage: bdump <swi> <mode> <start> <end> <param>")); return; }
    uint32_t swi = v[0], mode = v[1], start = v[2] & 0xFFFFu, end = v[3] & 0xFFFFu;
    int32_t param = (int32_t)v[4];
    if (end < start || mode > 7) { Serial.println(F("  bad range/mode")); return; }
    Serial.print(F("BD ")); Serial.print(swi, HEX);
    Serial.print(' '); Serial.print(mode);
    Serial.print(F(" 0x")); Serial.print(start, HEX);
    Serial.print(F(" 0x")); Serial.print(end, HEX);
    Serial.print(' '); Serial.println(param);
    uint32_t col = 0;
    for (uint32_t k = start; k <= end; k++) {
        int32_t s = (int32_t)(int16_t)k;
        uint32_t in[4] = { 0, 0, 0, 0 };
        switch (mode) {
            case 0: in[0] = (uint32_t)s; break;
            case 1: in[0] = k * k + (uint32_t)param; break;
            case 2: in[0] = (uint32_t)s; in[1] = (uint32_t)s; break;
            case 3: in[0] = (uint32_t)s; in[1] = (uint32_t)(-s); break;
            case 4: in[0] = (uint32_t)s; break;
            case 5: in[1] = (uint32_t)s; break;
            case 6: in[0] = (uint32_t)s; in[1] = (uint32_t)(s + param); break;
            case 7: in[0] = (uint32_t)(s + param); in[1] = (uint32_t)s; break;
        }
        SwiResult r = worker_exec(CMD_EXEC_SWI, swi, in, 0, 0, nullptr, nullptr, 1);
        if (r.magic != RESP_MAGIC || r.status != ST_OK) {
            if (col) Serial.println();
            Serial.print(F("DESYNC 0x")); Serial.println(k, HEX);
            return;
        }
        char buf[10];
        snprintf(buf, sizeof(buf), "%08lX", (unsigned long)r.r[0]);
        Serial.print(buf);
        if (++col == 8) { Serial.println(); col = 0; }
        else Serial.print(' ');
    }
    if (col) Serial.println();
    Serial.println(F("DONE"));
}

static void handle_line(char *line) {
    while (*line == ' ') line++;
    if (line[0] == '\0') return;
    char *sp = strchr(line, ' ');
    char *args = sp ? sp + 1 : (char *)"";
    if (sp) *sp = '\0';

    if      (!strcmp(line, "boot")) do_boot();
    else if (!strcmp(line, "sync")) { g_booted = worker_sync();
        Serial.println(g_booted ? F("sync OK") : F("sync FAILED")); }
    else if (!strcmp(line, "cal"))  do_cal();
    else if (!strcmp(line, "ping")) {
        uint32_t n = parse_u32(args);
        uint32_t in[4] = { 0, 0, 0, 0 };
        SwiResult r = worker_exec(CMD_PING, n, in, 0, 0, nullptr, nullptr);
        Serial.print(F("  pong: 0x")); Serial.println(r.r[0], HEX);
    }
    else if (!strcmp(line, "swi"))  { if (!g_booted) Serial.println(F("not booted")); else do_swi(args); }
    else if (!strcmp(line, "load")) do_load(args);
    else if (!strcmp(line, "nudge")) {
        // Clock <n> extra bits (SI held high) to walk the slave's 32-bit shift
        // window back into alignment after a mid-arm bit slip.
        uint32_t n = parse_u32(args);
        if (n < 1 || n > 32) { Serial.println(F("usage: nudge <1..32>")); return; }
        uint32_t got = gba_xfer(0xFFFFFFFFu, (uint8_t)n);
        Serial.print(F("  nudged ")); Serial.print(n);
        Serial.print(F(" bits, read 0x")); Serial.println(got, HEX);
    }
    else if (!strcmp(line, "swix")) { if (!g_booted) Serial.println(F("not booted")); else do_swix(args); }
    else if (!strcmp(line, "swir")) { if (!g_booted) Serial.println(F("not booted")); else do_swix(args, CMD_EXEC_SWI_REGS); }
    else if (!strcmp(line, "swf"))  { if (!g_booted) Serial.println(F("not booted")); else do_swix(args, CMD_EXEC_RAW); }
    else if (!strcmp(line, "execdelay")) {
        uint32_t ms = parse_u32(args);
        if (ms < 1 || ms > 5000) { Serial.println(F("usage: execdelay <1..5000 ms>")); return; }
        g_exec_delay_ms = ms;
        Serial.print(F("  exec delay = ")); Serial.print(ms); Serial.println(F(" ms"));
    }
    else if (!strcmp(line, "atdump")) { if (!g_booted) Serial.println(F("not booted")); else do_atdump(args); }
    else if (!strcmp(line, "bdump"))  { if (!g_booted) Serial.println(F("not booted")); else do_bdump(args); }
    else if (!strcmp(line, "gap")) {
        uint32_t us = parse_u32(args);
        if (us < 50 || us > 10000) { Serial.println(F("usage: gap <50..10000 us>")); return; }
        gba_word_gap_us = us;
        Serial.print(F("  word gap = ")); Serial.print(us); Serial.println(F(" us"));
    }
    else if (!strcmp(line, "help")) {
        Serial.println(F("commands: boot | sync | cal | ping <n> | swi <num> <r0> <r1> <r2> <r3> | load <idx> <w...> | swix <num> <r0..r3> <flags> <in_words> | help"));
    }
    else Serial.println(F("unknown command (try 'help')"));
}

void setup() {
    Serial.begin(115200);
    gba_link_init();
    while (!Serial) { /* wait for USB CDC on native-USB boards */ }
    Serial.println(F("GBA BIOS reference host. Put the GBA in multiboot mode, then type 'boot'."));
}

void loop() {
    static char buf[160];
    static uint8_t len = 0;
    while (Serial.available()) {
        char c = (char)Serial.read();
        if (c == '\r') continue;
        if (c == '\n') { buf[len] = '\0'; handle_line(buf); len = 0; }
        else if (len < sizeof(buf) - 1) buf[len++] = c;
    }
}
