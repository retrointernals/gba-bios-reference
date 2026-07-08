// Minimal GBA I/O register definitions used by the worker ROM.
// Written from public hardware documentation (no libgba dependency) so the
// project stays self-contained and cleanly licensed.
#ifndef WORKER_REGS_H
#define WORKER_REGS_H

#include <stdint.h>

#define REG8(a)  (*(volatile uint8_t  *)(a))
#define REG16(a) (*(volatile uint16_t *)(a))
#define REG32(a) (*(volatile uint32_t *)(a))

// Interrupts
#define REG_IME  REG16(0x04000208)

// Serial (Normal mode, 32-bit)
#define REG_SIODATA32 REG32(0x04000120)
#define REG_SIOCNT    REG16(0x04000128)
#define REG_RCNT      REG16(0x04000134)

// SIOCNT bits (Normal mode)
#define SIO_CLK_EXT   (0 << 0)   // external clock -> we are the slave
#define SIO_CLK_INT   (1 << 0)   // internal clock -> we would be master
#define SIO_32BIT     (1 << 12)  // 32-bit transfer length
#define SIO_START     (1 << 7)   // start / busy flag
#define SIO_MODE_NORMAL (0 << 12 | 0) // RCNT[15:14]=00 selects serial (not GPIO)

// Timers (used for cycle measurement)
#define REG_TM0CNT_L REG16(0x04000100)
#define REG_TM0CNT_H REG16(0x04000102)
#define REG_TM1CNT_L REG16(0x04000104)
#define REG_TM1CNT_H REG16(0x04000106)
#define TM_ENABLE   (1 << 7)
#define TM_CASCADE  (1 << 2)  // count up when the lower timer overflows
#define TM_FREQ_1   (0 << 0)  // prescaler F/1: one tick per system cycle

// Display (needed only to keep a stable state; forced blank while running)
#define REG_DISPCNT REG16(0x04000000)

#endif // WORKER_REGS_H
