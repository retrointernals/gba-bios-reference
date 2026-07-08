// GBA BIOS worker ROM — receives commands from the Pico host over the link
// cable, runs BIOS SWIs with controlled registers, measures their cycle cost,
// and returns the results. See worker/source/protocol.h for the wire format.

#include <stdint.h>
#include "regs.h"
#include "sio.h"
#include "protocol.h"

// Scratch buffer for pointer-based SWIs (source/dest of CpuSet, decompressors,
// affine, etc.). Placed at a fixed EWRAM address well past our (~2 KiB) image,
// NOT in IWRAM — IWRAM is only 32 KiB and its top holds the BIOS stacks/state.
// 32-byte aligned base so the host can satisfy CpuFastSet alignment.
#define SCRATCH_WORDS 0x2000  // 32 KiB
#define scratch ((volatile uint32_t *)0x02010000)

// run_swi / run_swi_regs live in swi_exec.s (run from IWRAM for stable timing).
extern void run_swi(uint32_t num, const uint32_t in[4],
                    uint32_t out[4], uint32_t *cycles);
// Canary-based clobber audit; leaves a 15-word register/CPSR snapshot in
// scratch[0..14] (see swi_exec.s).
extern void run_swi_regs(uint32_t num, const uint32_t in[4],
                         uint32_t out[4], uint32_t *cycles);

// SWIs that halt, sleep, or reset the CPU would break the test harness. They
// need dedicated fixtures (documented separately) and are refused here.
static int is_blacklisted(uint32_t swi) {
    switch (swi) {
        case 0x00: // SoftReset
        case 0x01: // RegisterRamReset (corrupts SIO regs — would kill the link)
        case 0x02: // Halt
        case 0x03: // Stop
        case 0x04: // IntrWait
        case 0x05: // VBlankIntrWait
        case 0x25: // MultiBoot
        case 0x26: // HardReset
        case 0x27: // CustomHalt
            return 1;
        default:
            return 0;
    }
}

static void send_response(const ResponseFrame *r) {
    const uint32_t *w = (const uint32_t *)r;   // w[0] == RESP_MAGIC
    // Resync: while executing an SWI we do not clock the link, so the host has
    // been idle-polling and may be misaligned. Announce RESP_MAGIC until the host
    // answers HOST_ACK; that exchange re-aligns both sides. Then send the body
    // (words 1..7: status, r0-r3, cycles, out_words).
    while (sio_xfer32(RESP_MAGIC) != HOST_ACK) { }
    for (int i = 1; i < FRAME_WORDS; i++) sio_xfer32(w[i]);
}

int main(void) {
    REG_IME = 0;               // no interrupts: keep timing clean and SIO polled
    REG_DISPCNT = 0x0080;      // forced blank; we render nothing
    sio_init();

    // Handshake: present WORKER_READY until the host sends HOST_HELLO.
    while (sio_xfer32(WORKER_READY) != HOST_HELLO) { }

    for (;;) {
        // 1. Receive the fixed 8-word command frame.
        uint32_t f[FRAME_WORDS];
        for (int i = 0; i < FRAME_WORDS; i++) f[i] = sio_xfer32(WORKER_READY);

        uint32_t opcode    = f[0];
        uint32_t swi_num   = f[1];
        uint32_t in[4]     = { f[2], f[3], f[4], f[5] };
        uint32_t reg_flags = f[6];
        uint32_t in_words  = f[7];
        uint32_t out_words_req = reg_flags >> 8;   // high bits carry the readback size

        if (in_words > SCRATCH_WORDS)     in_words = SCRATCH_WORDS;
        if (out_words_req > SCRATCH_WORDS) out_words_req = SCRATCH_WORDS;

        // 2. Receive scratch input payload (if any).
        for (uint32_t i = 0; i < in_words; i++) scratch[i] = sio_xfer32(WORKER_READY);

        // Resolve scratch-relative register arguments to absolute addresses.
        for (int k = 0; k < 4; k++)
            if (reg_flags & (REGF_R0_SCRATCH << k))
                in[k] = (uint32_t)scratch + in[k];

        // 3. Execute.
        ResponseFrame r = { RESP_MAGIC, ST_OK, 0, 0, 0, 0, 0, 0 };
        uint32_t out[4] = { 0, 0, 0, 0 };
        uint32_t cycles = 0;

        switch (opcode) {
            case CMD_PING:
                r.r0 = swi_num;  // echo
                break;
            case CMD_NOP:
                break;
            case CMD_CALIBRATE:
                run_swi(SWI_CAL_INDEX, in, out, &cycles);
                break;
            case CMD_EXEC_SWI:
                if (swi_num > 0x2A)             r.status = ST_BAD_SWI;
                else if (is_blacklisted(swi_num)) r.status = ST_BLACKLISTED;
                else {
                    run_swi(swi_num, in, out, &cycles);
                    r.out_words = out_words_req;
                }
                break;
            case CMD_EXEC_RAW:
                // Fixture path: no blacklist. Halt-class SWIs return once the
                // host-prepared wake source fires; reset-class SWIs never
                // return (the host re-syncs or re-multiboots instead).
                if (swi_num > 0x2A)             r.status = ST_BAD_SWI;
                else {
                    run_swi(swi_num, in, out, &cycles);
                    r.out_words = out_words_req;
                }
                break;
            case CMD_EXEC_SWI_REGS:
                // 0x2B (no-op stub) is allowed here as the audit baseline.
                if (swi_num > SWI_CAL_INDEX)    r.status = ST_BAD_SWI;
                else if (swi_num != SWI_CAL_INDEX && is_blacklisted(swi_num))
                                                r.status = ST_BLACKLISTED;
                else {
                    run_swi_regs(swi_num, in, out, &cycles);
                    r.out_words = out_words_req;
                }
                break;
            default:
                r.status = ST_BAD_OPCODE;
                break;
        }

        r.r0 = (opcode == CMD_PING) ? swi_num : out[0];
        r.r1 = out[1];
        r.r2 = out[2];
        r.r3 = out[3];
        r.cycles = cycles;

        // 4. Send the response frame, then any requested scratch readback.
        send_response(&r);
        for (uint32_t i = 0; i < r.out_words; i++) sio_xfer32(scratch[i]);
    }
}
