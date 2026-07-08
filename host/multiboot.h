// GBA multiboot uploader (master side). Boots a stock GBA sitting in its BIOS
// multiboot-wait state by streaming a multiboot image over the link cable.
// The protocol and cipher/CRC constants are hardware-verified; see
// docs/multiboot_protocol.md.
#ifndef MULTIBOOT_H
#define MULTIBOOT_H

#include <stdint.h>

typedef struct {
    bool     ok;          // true if the slave accepted the image (CRCs matched)
    uint16_t host_crc;    // CRC the host computed over the payload
    uint16_t slave_crc;   // CRC the slave reported back
    int      fail_stage;  // 0 = success; otherwise the phase that aborted (1..6)
} MultibootResult;

// image/length: the full multiboot .gba (header at offset 0, payload from 0xC0).
// length must be a multiple of 4, >= 0xC0, and <= 0x40000 (256 KiB).
MultibootResult gba_multiboot(const uint8_t *image, uint32_t length);

#endif // MULTIBOOT_H
