// Bit-banged GBA SIO Normal-mode MASTER, portable Arduino API.
//
// The host is the master: it drives the serial clock (SC) and shifts words in
// and out full-duplex. Works on any Arduino-compatible board; only the three
// pin numbers change.
//
// PINOUT (default = Raspberry Pi Pico, arduino-pico core: GPn == Arduino pin n)
//   Cable signal   Dir (host view)          Default pin
//   -----------    ---------------------    -----------
//   SC  (clock)    OUTPUT  (host drives)    GP2  (pin 2)
//   SI  (data in   OUTPUT  (host -> GBA)    GP3  (pin 3)   [GBA's serial-IN]
//        to GBA)
//   SO  (data out  INPUT   (GBA -> host)    GP4  (pin 4)   [GBA's serial-OUT]
//        of GBA)
//   GND            —                        any GND (Pico physical pin 3)
//
// ELECTRICAL: the GBA link is 3.3 V and self-powered — do NOT connect the host's
// VCC/VBUS to the cable, only GND + the three signals. 3.3 V boards (Pico, ESP32)
// connect directly; 5 V boards (AVR Uno) need level shifting on SC and SI.
#ifndef GBA_LINK_H
#define GBA_LINK_H

#include <stdint.h>

#ifndef PIN_SC
#define PIN_SC 2   // clock  (output)
#endif
#ifndef PIN_SI
#define PIN_SI 3   // host -> GBA SI (output)
#endif
#ifndef PIN_SO
#define PIN_SO 4   // GBA SO -> host (input)
#endif

// Half clock period, microseconds. The slave is clocked externally so the exact
// rate is not critical; 4 us works reliably on a Raspberry Pi Pico.
#ifndef GBA_LINK_HALF_US
#define GBA_LINK_HALF_US 4
#endif

// Idle gap after each 32-bit exchange. The GBA multiboot slave runs BIOS handler
// code between SIO transfers and drops words if clocked back-to-back, so give it
// time to catch up. (Verified on hardware: without this the transfer corrupts.)
#ifndef GBA_LINK_WORD_GAP_US
#define GBA_LINK_WORD_GAP_US 2000
#endif

void     gba_link_init(void);
uint32_t gba_xfer(uint32_t out, uint8_t nbits);  // exchange nbits, MSB first

extern uint32_t gba_word_gap_us;   // runtime inter-exchange gap (default above)

// Every exchange is 32-bit. A 16-bit command is sent in the low half of a 32-bit
// word and the slave's reply comes back in the HIGH half (the GBA "32-bit
// protocol"). This is why there is no separate one-transfer reply delay.
static inline uint32_t gba_xfer32(uint32_t out) { return gba_xfer(out, 32); }
static inline uint32_t gba_xfer16(uint32_t out) { return (gba_xfer(out & 0xFFFFu, 32) >> 16) & 0xFFFFu; }

#endif // GBA_LINK_H
