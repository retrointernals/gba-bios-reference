# Measurement tooling (host-side Python)

Scripts that drive the Pico host's USB-serial console (`/dev/cu.usbmodem1101`,
115200 baud — edit `PORT` at the top of each script) to run the measurement
campaigns whose results live in `results/`. Requires `pyserial`.

| Script | Purpose |
|--------|---------|
| `gbaser.py` | one-shot console helper: `gbaser.py cmd "<line>" [timeout]` |
| `measure1.py` | phase 1: math/memory/affine SWIs via `swi` (register args only) |
| `measure_sound2.py` | sound SWIs, one at a time, with automatic bit-slip recovery and DMA-off discipline |
| `gen_vectors.py` | builds LZ77/RLE/Huffman/Diff/BitUnPack test vectors, self-tests them against local decoders, writes `vectors.py` |
| `measure2.py` | phase 2: decompressors via `load`/`swix` with round-trip verification (imports `vectors.py`) |
| `vram_check.py` | LZ77-VRAM follow-up: disp≥2 (safe) verification + full dump of the disp=1 unflushed-halfword behavior |
| `recover.py` | standalone bit-slip recovery: walks `nudge 1` + `ping` until the link realigns, then resyncs and stops the PCM DMA |
| `atdump_drv.py` | ArcTan full-input dump driver: `test` (gap-stability check) or `full <csv> [gap_us]` — chunked, with desync recovery + resume |
| `analyze_arctan.py` | verifies the dump bit-for-bit against the extracted-coefficient model (32-bit wrap + ASR emulated) and prints the error-curve statistics |
| `bdump_drv.py` | Sqrt perfect-square±1 + ArcTan2 boundary campaign over the generic `bdump` host command (9 sweeps, chunked, desync recovery) |
| `fixtures1.py` | blacklisted-SWI fixtures: poke/peek rig (CpuSet-based), IRQ-handler install, Halt/IntrWait/VBlankIntrWait tests |
| `fixtures2.py` | RegisterRamReset per-flag I/O snapshot diff fixture |
| `stop_fixture.py` | Stop fixture (keypad wake; leaves the link idle for the button press) |
| `audit_clobber.py` / `audit_clobber2.py` | clobbered-register audit over all SWIs via `swir` (pass 2 = canaries in unused input registers) |
| `measure3.py` | phase 3: decompressor anomaly tests (odd sizes, type nibbles, Huffman overshoot, size-0, BIOS guards) with sentinel-verified destinations |
| `analyze_boundary.py` | verifies both dumps: exhaustive Sqrt floor check, and a bit-exact ArcTan2 reference model (octant dispatch + Div + ArcTan) |

Typical order: `gen_vectors.py` → `measure1.py <csv> math` →
`measure_sound2.py <csv>` → `measure2.py <csv>`. If any run reports
`desync`, run `recover.py` (see `host/README.md` § Bit-slip hazard).
