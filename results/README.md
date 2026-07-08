# Hardware measurement results

Raw cycle-count logs from the 2026-07-08 measurement campaign on a real GBA
(worker ROM + Pico host; see `docs/02_hardware_verification_checklist.md`
§ Measurement setup for conditions, and `tools/` for the scripts that produced
these files).

| File | Contents |
|------|----------|
| `cycles_phase1_math.csv` | Div, DivArm, Sqrt, ArcTan, ArcTan2, CpuSet, CpuFastSet, GetBiosChecksum, BgAffineSet, ObjAffineSet — register-argument runs via the `swi` console command |
| `cycles_phase1_sound.csv` | Sound driver SWIs (0x19-0x24, 0x28-0x2A), measured with the PCM-DMA-off discipline (SoundDriverVsyncOff after every DMA-starting call) |
| `cycles_phase2_decomp.csv` | BitUnPack + all decompressors (0x10-0x18) with real compressed vectors via `load`/`swix`; the `verify` column is the round-trip check of the readback against the expected output |
| `arctan_full_dump.csv` | ArcTan (SWI 0x09) output for **all** 65536 inputs (`input_u16` is the raw 16-bit input, sign-extended into r0; `r0_out` the raw 32-bit result). Collected with the `atdump` host command at `gap 300` in 11.5 min; matches the extracted algorithm bit-for-bit (`tools/analyze_arctan.py`) |
| `sqrt_squares_dump.csv` | Sqrt (SWI 0x08) at every perfect square ±1: k, `Sqrt(k²−1)`, `Sqrt(k²)`, `Sqrt(k²+1)` for k=0..0xFFFF (`bdump` mode 1). Floor rounding confirmed with zero deviations (`tools/analyze_boundary.py`) |
| `blacklist_fixtures1.csv` | Fixture runs of the formerly-blacklisted SWIs: Halt/CustomHalt (TM2 wake), IntrWait variants, VBlankIntrWait, Stop (keypad wake, frozen timers), SoftReset, HardReset |
| `blacklist_rrr.csv` | RegisterRamReset per-flag-bit I/O snapshot diffs with seeded registers + palette/VRAM/OAM sentinels |
| `clobber_audit.csv` / `clobber_audit_pass2.csv` | Clobbered-register audit over all 34 SWIs (`swir` canary harness): r0–r12 after the call + CPSR before/after. Pass 2 also seeds unused input registers with canaries to distinguish "preserved" from "coincidentally zero" |
| `cycles_phase3_anomaly.csv` | Decompressor anomaly tests with sentinel-filled destinations: odd output lengths (Vram drop / Wram exact / Diff16 round-up), wrong type nibbles, Huffman non-word-aligned sizes, size-0 for Huffman/BitUnPack, and the three BIOS-source guards |
| `arctan2_boundary_dump.csv` | ArcTan2 (SWI 0x0A) octant-boundary sweep: lines `diag` (k,k), `anti` (k,−k), `xaxis` (k,0), `yaxis` (0,k), `diag_above` (k,k+1), `diag_below` (k,k−1) over all s16 k (`bdump` modes 2–6). Matches the reference model bit-for-bit (`tools/analyze_boundary.py`) |

Columns: input registers, output registers (r0-r3), and `net_cycles_runs` — net
cycles (raw − 13-cycle baseline) for each of the 3 repetitions, `;`-separated.
Every measurement was identical across repetitions unless the doc says
otherwise (a few sound SWIs are state-dependent on the first call).

Notes:
- `lz77v_mixed_256` is *expected* to report `MISMATCH`: the stream contains
  disp=1 back-references, which are illegal for the VRAM variant. The captured
  output documents the unflushed-halfword behavior (see
  `docs/swi_12_lz77uncompvram.md`). The VRAM-safe (disp ≥ 2) run decodes
  correctly (`tools/vram_check.py`).
- `cpufastset_n12_overshoot`: readback showed exactly 16 words written for
  count=12 (rounds up to the next 8-word block).
