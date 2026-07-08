# GBA BIOS reference — Arduino host

Boots the worker ROM (`../worker/`) onto a real GBA over the link cable, then
drives it from a USB-serial console: run BIOS SWIs, read back registers and cycle
counts. Portable across Arduino-compatible **3.3 V** boards — only the three pin
numbers change.

## Wiring

The GBA link connector (looking into the socket on the GBA):

```
   ___________
  / 6  4  2  \      1 = VCC 3.3V   (leave UNCONNECTED — GBA is self-powered)
  \  5  3  1 /      2 = SO  (GBA data out) -> host input
   ‾‾‾‾‾‾‾‾‾‾‾      3 = SI  (GBA data in)  <- host output
                    4 = SD  (unused here)
                    5 = SC  (clock)        <- host output
                    6 = GND
```

Default host pins (Raspberry Pi Pico, earlephilhower `arduino-pico` core where
`GPn` == Arduino pin `n`):

| Cable signal | Direction (host) | Host pin | Pico pin |
|--------------|------------------|----------|----------|
| SC (clock)   | output           | GP2      | pin 4    |
| SI (→ GBA)   | output           | GP3      | pin 5    |
| SO (← GBA)   | input            | GP4      | pin 6    |
| GND          | —                | GND      | pin 3    |

Change the pins by editing the `PIN_SC/PIN_SI/PIN_SO` defines in `gba_link.h`
(or pass `-DPIN_SC=...` build flags). **VCC is never connected** — only GND and
the three signals.

**Electrical:** the GBA link is 3.3 V. Pico and ESP32 connect directly. A 5 V
board (AVR Uno) needs level shifting on the host outputs SC and SI.

## Build & upload (arduino-cli)

Regenerate the embedded worker image whenever the worker ROM changes:

```
python3 gen_image_header.py ../worker/bios_worker_mb.gba worker_image.h
```

For a Raspberry Pi Pico (install the earlephilhower core once):

```
arduino-cli core install rp2040:rp2040 \
  --additional-urls https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json
arduino-cli compile --fqbn rp2040:rp2040:rpipico .
arduino-cli upload  --fqbn rp2040:rp2040:rpipico -p /dev/tty.usbmodemXXXX .
```

Any other 3.3 V board works with its own FQBN (the sketch is portable).

## Usage

1. Put the GBA in multiboot-wait mode: no cartridge (or a passthrough), power on
   — the BIOS shows the boot logo and listens on the link port.
2. Open the serial monitor at 115200 baud.
3. Commands:

```
boot                              upload the worker image and synchronise
sync                              re-synchronise with an already-booted worker
cal                               measure timing-harness overhead (do once after boot)
ping <n>                          echo test (worker returns n)
swi <num> <r0> <r1> <r2> <r3>     run a BIOS SWI; prints r0-r3 and net cycles
load <idx> <w0> [w1 ...]          stage payload words into the host-side buffer
swix <num> <r0..r3> <flags> <in_words>
                                  run a SWI with a scratch payload: the staged
                                  words are written to the worker's EWRAM scratch
                                  (0x02010000) first; flags bits 0-3 rebase
                                  r0-r3 as scratch-relative (REGF_R*_SCRATCH),
                                  flags >> 8 = words to read back and print
swir <num> <r0..r3> <flags> <in_words>
                                  like swix but via the clobber-audit opcode:
                                  the worker calls the SWI with canaries in
                                  r4-r12 and leaves r0-r12 + CPSR before/after
                                  (15 words) in scratch[0..14] for readback
swf <num> <r0..r3> <flags> <in_words>
                                  like swix but WITHOUT the blacklist: runs
                                  halt/reset-class SWIs for fixture tests (set
                                  up wake sources first; expect resets to drop
                                  the link until sync/boot)
execdelay <1..5000>               set the idle wait between sending a command
                                  and polling for the response (default 10 ms;
                                  raise for SWIs that sleep, e.g. Halt fixtures)
nudge <1..32>                     clock extra bits to re-align a bit-slipped link
atdump <start_u16> <end_u16>      batch ArcTan (SWI 0x09) dump: runs every input
                                  in the range (sign-extended into r0), prints
                                  raw r0 results 8 per line; stops with a
                                  DESYNC marker so a driver can recover+resume
bdump <swi> <mode> <start> <end> <param>
                                  generic batch dump over a 16-bit k-sweep;
                                  modes: 0 r0=sx(k) | 1 r0=k*k+param |
                                  2 (k,k) | 3 (k,-k) | 4 (k,0) | 5 (0,k) |
                                  6 (k,k+param) | 7 (k+param,k); same wire
                                  format as atdump
gap <50..10000>                   set the inter-exchange gap in µs (default 2000;
                                  300 µs verified stable with this worker,
                                  ~3.5x faster for batch dumps)
help
```

After `sync` (or any bit-slip recovery), the worker may be mid-frame: the first
command is consumed as a sacrificial resync and returns stale data — issue a
`ping` and discard it.

Example — integer square root of 0x100000 (SWI 0x08, Sqrt), verified on hardware:

```
> boot
  multiboot OK
  handshake OK
> cal
  calibration baseline = 13 cycles ...
> swi 0x08 0x100000 0 0 0
  r0=0x400 r1=0x400 r2=0x0 r3=0x400  cycles=264 (raw 277)
```

## Protocol notes

- **Every link exchange is 32-bit.** A 16-bit command goes in the low half of a
  32-bit word and the slave's reply comes back in the **high half** (`gba_xfer16`
  handles this) — there is no separate one-transfer reply delay.
- **Cipher/CRC are hardware-verified** normal-mode constants: key `0x43202F2F`,
  CRC init `0xC387` / poly `0xC37B`, seed `m = 0xFFFF_cc_pp`, final value
  `f = 0xFFFF_rr_hh`. See `docs/multiboot_protocol.md`.
- **A ~2 ms gap between exchanges** (`GBA_LINK_WORD_GAP_US`) is required — the GBA
  runs BIOS handler code between SIO transfers and drops words if clocked
  back-to-back. Reduce it only if you confirm the transfer stays clean.
- **Timing knob:** `GBA_LINK_HALF_US` (half clock period). 4 µs is reliable on a Pico.

## Worker command link

Each command runs the SWI on the GBA, which does not clock the link while
computing. The host stays idle for `WORKER_EXEC_DELAY_MS` (default 10 ms, covers
the slowest current SWI, GetBiosChecksum at ~2.4 ms), then the worker announces
`RESP_MAGIC` and the host acknowledges with `HOST_ACK` — this resync handshake
keeps the two aligned across arbitrary SWI runtimes. Raise the delay only if a
future SWI runs longer than ~10 ms.

## Bit-slip hazard and recovery (`nudge`)

The worker's SIO slave arms each 32-bit transfer in software. If the GBA-side
timing is perturbed while the host is clocking — observed in practice after
`SoundDriverInit` (0x1A) left the PCM sample timer + DMA1/2 FIFO running — the
slave can arm mid-burst and its 32-bit shift window ends up offset by a few
bits. From then on every exchange is rotated garbage and `sync` cannot fix it
(word-level resync assumes bit alignment).

Recovery, verified on hardware (a 4-bit slip was walked back in 4 steps):

1. `nudge 1` — clocks one extra bit to shift the slave's window.
2. `ping <nonzero>` — if the reply is still `0x0`, repeat. When a nonzero word
   comes back the windows are aligned again (the first reply is the worker's
   stale pending response).
3. `sync`, then one sacrificial `ping`, then `cal` — normal operation resumes.

Prevention: run `swi 0x28 0 0 0 0` (SoundDriverVsyncOff) immediately after any
sound SWI that starts the PCM timer/DMA (0x1A SoundDriverInit, 0x1D
SoundDriverVSync, 0x29 SoundDriverVsyncOn, and 0x1B SoundDriverMode with a
frequency change).
