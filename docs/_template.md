# SWI 0xNN — Name

- Entry: `0x00000000` (ARM/THUMB)
- Status: draft (static analysis only) / verified (hardware-checked)

## Summary
One-paragraph description of what the function does.

## Parameters
| Reg | In | Meaning |
|-----|----|---------|
| r0 | ... | ... |

## Returns
| Reg | Out | Meaning |
|-----|-----|---------|
| r0 | ... | ... |

## Clobbered registers
List registers modified/destroyed beyond documented return values.

## Algorithm
Describe the algorithm in your own words (this is the clean-room deliverable).
Include real magic constants / polynomial coefficients read from the binary.
Do NOT paste raw disassembly listings; describe behavior.

## Edge cases & known bugs
- Length 0, invalid header, overflow, division by zero, alignment, etc.

## Cycle count
TBD (hardware measurement) — note the loop structure so cost can be predicted.

## Open questions (need hardware verification)
- ...

## GBATEK cross-reference
Note where this agrees with / adds to GBATEK.
