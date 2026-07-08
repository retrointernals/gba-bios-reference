// GBA BIOS worker ROM <-> Pico host wire protocol.
//
// Physical layer: SIO Normal mode, 32-bit, full duplex.
//   The Pico is the MASTER and supplies the shift clock (SC).
//   The GBA runs as SLAVE (external clock). Every clocked 32-bit tick
//   exchanges one word in each direction simultaneously.
//
// Framing: everything is a sequence of 32-bit little-endian words. There is no
// variable-length framing inside a command/response: sizes are fixed (8 words)
// so both sides stay in lockstep by counting words. Variable payload (scratch
// buffers) follows the fixed frame and its word count is carried in the frame.
//
// Handshake (once, at power-on / after multiboot):
//   Worker presents WORKER_READY on every clocked word until it receives
//   HOST_HELLO; then it enters the command loop.
//
// Command loop, per iteration:
//   1. Host clocks in an 8-word CommandFrame (worker emits WORKER_READY as filler).
//   2. If cmd.in_words > 0, host clocks that many words into the scratch buffer.
//   3. Worker executes and clocks out an 8-word ResponseFrame.
//   4. If resp.out_words > 0, host clocks that many words out of the scratch buffer.

#ifndef WORKER_PROTOCOL_H
#define WORKER_PROTOCOL_H

#include <stdint.h>

#define WORKER_READY  0x52454144u  // "READ" — filler/idle word from worker
#define HOST_HELLO    0x48454C4Fu  // "HELO" — host handshake trigger
#define RESP_MAGIC    0x52455350u  // "RESP" — worker's response-ready announce
#define HOST_ACK      0x4841434Bu  // "HACK" — host ack that re-aligns the response

// Opcodes (CommandFrame.opcode)
#define CMD_NOP       0x00u
#define CMD_EXEC_SWI  0x01u  // run a BIOS SWI with given registers, measure cycles
#define CMD_PING      0x02u  // reply with RESP_MAGIC and echo, no SWI
#define CMD_CALIBRATE 0x03u  // run the timing harness around a no-op (overhead baseline)
#define CMD_EXEC_SWI_REGS 0x04u  // like CMD_EXEC_SWI, but with r4-r12 canaries; the
                                 // r0-r12 + CPSR before/after snapshot (15 words) is
                                 // left in scratch[0..14] for out_words readback.
                                 // swi_num 0x2B (no-op) allowed as baseline.

// Status codes (ResponseFrame.status)
#define ST_OK          0x00u
#define ST_BAD_OPCODE  0x01u
#define ST_BLACKLISTED 0x02u  // SWI would halt/reset the worker; refused
#define ST_BAD_SWI     0x03u  // SWI number out of range

// Register-fixup flags (CommandFrame.reg_flags): if bit i is set, input
// register r[i] is interpreted as an OFFSET into the scratch buffer, i.e. the
// worker replaces it with (scratch_base + r[i]) before the call. This lets the
// host place pointer arguments (source/dest) without knowing the absolute
// address of the worker's scratch region.
#define REGF_R0_SCRATCH  (1u << 0)
#define REGF_R1_SCRATCH  (1u << 1)
#define REGF_R2_SCRATCH  (1u << 2)
#define REGF_R3_SCRATCH  (1u << 3)

#define CMD_EXEC_RAW  0x05u  // like CMD_EXEC_SWI but WITHOUT the blacklist check.
                             // For fixture-driven runs of Halt/IntrWait/Reset etc.
                             // The host must set up wake sources / expect resets.

// Special "SWI number" used by CMD_CALIBRATE / internal: index of the no-op stub.
#define SWI_CAL_INDEX  0x2Bu

// On-wire CommandFrame is exactly 8 words, in this order:
//   [0]=opcode [1]=swi_num [2]=r0 [3]=r1 [4]=r2 [5]=r3 [6]=reg_flags [7]=in_words
typedef struct {
    uint32_t opcode;     // CMD_*
    uint32_t swi_num;    // 0x00..0x2A
    uint32_t r0, r1, r2, r3;  // input register values (or scratch offsets, see reg_flags)
    uint32_t reg_flags;  // REGF_*
    uint32_t in_words;   // number of scratch words the host will send after this frame
} CommandFrame;  // 8 words

typedef struct {
    uint32_t magic;      // RESP_MAGIC
    uint32_t status;     // ST_*
    uint32_t r0, r1, r2, r3;  // output register values after the SWI
    uint32_t cycles;     // TM0/TM1 timer delta across the call (raw; subtract CALIBRATE)
    uint32_t out_words;  // number of scratch words the host may clock out after this frame
} ResponseFrame;  // 8 words

#define FRAME_WORDS 8

#endif // WORKER_PROTOCOL_H
