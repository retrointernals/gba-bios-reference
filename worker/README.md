# GBA BIOS worker ROM

A tiny multiboot GBA program that executes BIOS SWIs on demand and reports their
register results and cycle cost back to a host (the Raspberry Pi Pico) over the
link cable. It is the measurement half of the dynamic-verification track: the
host feeds test vectors, the worker runs the real BIOS on real silicon.

## How it works

- **Transport:** SIO Normal mode, 32-bit, full duplex. The Pico is the master
  (drives the clock); the GBA is the slave. Every clocked word exchanges one
  32-bit value in each direction. See `source/protocol.h` for the wire format.
- **SWI execution (`source/swi_exec.s`):** `run_swi(num, in[4], out[4], *cycles)`
  loads r0–r3, starts TM0 (prescaler F/1 = one tick per system cycle) with TM1
  cascaded for the high 16 bits, invokes the SWI via a per-number stub
  (`svc #(N<<16); bx lr`), stops the timers, and returns r0–r3 plus the raw cycle
  count. It runs from **IWRAM** so the harness overhead is constant and small.
  Any ARM `svc #(N<<16)` reaches the correct BIOS entry whether that entry is ARM
  or THUMB — the BIOS dispatcher is mode-aware.
- **Cycle calibration:** the fixed harness overhead (timer start/stop, the stub
  jump) is identical every run. Send `CMD_CALIBRATE` once to measure it, then
  subtract that baseline from every `CMD_EXEC_SWI` result to get the net SWI cost.
- **Clobber audit** (`CMD_EXEC_SWI_REGS`): same harness, but r4–r12 are loaded
  with canaries (0xC4C4C4C4 … 0xCCCCCCCC) before the call, and a 15-word
  snapshot — r0–r12 after the SWI plus CPSR before/after — is left in
  `scratch[0..14]` for out_words readback. SWI number 0x2B (the no-op stub) is
  accepted here as the audit baseline; calibrate through this opcode since its
  overhead is slightly larger than `CMD_EXEC_SWI`'s.
- **Safety:** SWIs that halt, sleep, or reset — SoftReset, RegisterRamReset (it
  corrupts the SIO registers and would kill the link), Halt, Stop, IntrWait,
  VBlankIntrWait, MultiBoot, HardReset, CustomHalt — are refused with
  `ST_BLACKLISTED` on the normal opcode. `CMD_EXEC_RAW` (host `swf`) bypasses
  the blacklist for fixture-driven measurements: the host prepares wake sources
  (timer/keypad IRQs, a user IRQ handler poked into IWRAM) beforehand and
  re-syncs or re-multiboots after reset-class SWIs. See `tools/fixtures*.py`.
- **Scratch buffer:** pointer arguments (source/dest for CpuSet, decompressors,
  affine, BitUnPack) live in a 32 KiB EWRAM scratch region at `0x02010000`. The
  host sends input bytes into it and reads results back by offset; set the
  `REGF_rN_SCRATCH` flag so the worker turns register N from an offset into an
  absolute scratch address. The high bits of `reg_flags` (`>>8`) request how many
  scratch words to read back.

## Build

```
export DEVKITPRO=/opt/devkitpro
make            # produces bios_worker_mb.gba (multiboot image)
```

## Run

Upload `bios_worker_mb.gba` to a real GBA with the Pico multiboot host (see
`../host/`, still to be written). After boot the worker waits for `HOST_HELLO`,
then serves commands.

## Resync

The worker does not clock the link while an SWI runs, so after computing it
announces `RESP_MAGIC` until the host answers `HOST_ACK` (`send_response`); the
host stays idle over the compute window, then polls for that announce. This
handshake re-aligns the two sides regardless of how long the SWI took — verified
across GetBiosChecksum (~41000 cycles) interleaved with fast SWIs.

## Known limitations / TODO

- **Blacklisted SWIs** need bespoke fixtures (e.g. IntrWait driven by a timer IRQ,
  RegisterRamReset measured then link re-established, SoftReset via a trampoline).
- **Cycle counts** include the BIOS SWI dispatcher entry/exit; document whether
  each published figure is "with dispatcher" or net of it.
- **Clobbered-register audit:** currently only r0–r3 are captured. Extend
  `run_swi` to snapshot the full r0–r12 before/after for the clobber tables.
