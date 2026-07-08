// SIO Normal-mode 32-bit slave transfer.
//
// The GBA is the slave: the Pico master supplies the shift clock. Each call
// exchanges one 32-bit word — `out` is shifted out while the master's word is
// shifted in and returned.
//
// LIMITATION (skeleton): this is a bare busy-wait with no flow control on the
// idle gap between transfers. The host must not clock a new word while the
// worker is between sio_xfer32() calls. A robust version would gate on SO/SI
// ready lines; see worker/README.md.
#ifndef WORKER_SIO_H
#define WORKER_SIO_H

#include "regs.h"

static inline void sio_init(void) {
    REG_RCNT  = 0;                          // select serial (not GPIO)
    REG_SIOCNT = SIO_32BIT | SIO_CLK_EXT;   // normal 32-bit, external clock (slave), idle
}

static inline uint32_t sio_xfer32(uint32_t out) {
    REG_SIODATA32 = out;
    REG_SIOCNT = SIO_32BIT | SIO_CLK_EXT | SIO_START;  // arm; wait for master clock
    while (REG_SIOCNT & SIO_START) { }                 // busy until 32 bits clocked
    return REG_SIODATA32;
}

#endif // WORKER_SIO_H
