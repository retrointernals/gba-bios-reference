// Host-side mirror of the worker ROM wire protocol.
// Keep in sync with worker/source/protocol.h.
#ifndef HOST_PROTOCOL_H
#define HOST_PROTOCOL_H

#include <stdint.h>

#define WORKER_READY  0x52454144u  // "READ"
#define HOST_HELLO    0x48454C4Fu  // "HELO"
#define RESP_MAGIC    0x52455350u  // "RESP" — worker's response-ready announce
#define HOST_ACK      0x4841434Bu  // "HACK" — host ack that re-aligns the response

#define CMD_NOP       0x00u
#define CMD_EXEC_SWI  0x01u
#define CMD_PING      0x02u
#define CMD_CALIBRATE 0x03u
#define CMD_EXEC_SWI_REGS 0x04u  // clobber audit: r4-r12 canaries + 15-word snapshot
#define CMD_EXEC_RAW      0x05u  // no-blacklist execution for fixture runs

#define ST_OK          0x00u
#define ST_BAD_OPCODE  0x01u
#define ST_BLACKLISTED 0x02u
#define ST_BAD_SWI     0x03u

#define REGF_R0_SCRATCH  (1u << 0)
#define REGF_R1_SCRATCH  (1u << 1)
#define REGF_R2_SCRATCH  (1u << 2)
#define REGF_R3_SCRATCH  (1u << 3)
// High bits of reg_flags (>>8) request how many scratch words to read back.
#define REGF_OUTWORDS_SHIFT 8

#define SWI_CAL_INDEX  0x2Bu
#define FRAME_WORDS    8

#endif // HOST_PROTOCOL_H
