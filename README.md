# GBA BIOS Reference

An independent, clean-room **behavioral** reference for the Game Boy Advance BIOS —
in the spirit of GBATEK, aiming to be exhaustive and to add what GBATEK leaves out:
per-SWI edge cases, extracted constants, cycle counts, and hardware-measured
input/output tables.

## What this is / is NOT

- **IS:** documentation of *behavior and algorithms* written in our own words,
  test ROMs, and hardware-measured result dumps.
- **IS NOT:** the BIOS binary, or verbatim disassembly listings of it.

The BIOS is copyrighted. We document facts about its behavior (not protected),
the way GBATEK has done for years. We never commit `gba_bios.bin` or raw
disassembly dumps.

## Layout

- `docs/` — one page per SWI (`swi_XX_name.md`), plus protocol notes.
  - `00_swi_map.md` — vector table + SWI jump table (from the binary).
  - `_template.md` — page template.
  - `multiboot_protocol.md` — host-side multiboot protocol.
- `worker/` — GBA worker ROM (devkitARM): executes SWIs, measures results, replies over the link cable.
- `host/`  — portable Arduino host (Raspberry Pi Pico / ESP32 / any 3.3 V board): multiboot uploader + serial console (clean reimplementation from protocol docs).
- `tests/` — test vectors fed to the worker ROM.
- `results/` — hardware-measured output dumps (CSV).

## Method

1. **Static analysis** (Ghidra `ARM:LE:32:v4t` @ base 0, or objdump) → behavioral docs.
2. **Dynamic verification** — worker ROM runs each SWI on real hardware; the Pico
   host feeds vectors and logs results. This is where cycle counts, math-SWI error
   curves, and decompression edge cases get nailed down.

## Documentation site

The `docs/` tree is published as a static site with
[MkDocs](https://www.mkdocs.org/) + [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/).
Only `docs/` is published — the BIOS image and any analysis-side artifacts are never
part of the build.

Preview locally:

```bash
pip install -r requirements-docs.txt
mkdocs serve            # live preview at http://127.0.0.1:8000
mkdocs build --strict   # one-shot build into ./site (fails on any warning)
```

**Publishing to GitHub Pages** is automatic via
`.github/workflows/deploy-docs.yml`. The site is configured for
<https://retrointernals.github.io/gba-bios-reference/>. One-time setup:

1. Create the repo `retrointernals/gba-bios-reference` on GitHub and push this
   project to the `main` branch.
2. In the repo, go to **Settings → Pages → Build and deployment** and set
   **Source = "GitHub Actions"**.

Every push to `main` then rebuilds and redeploys the site. The workflow can also be
run manually from the Actions tab (`workflow_dispatch`). If you use a different
account or repo name, update `site_url` / `repo_url` / `repo_name` in `mkdocs.yml`.

## Licensing (intended)

- Documentation: CC-BY-4.0.
- Code (worker ROM, host firmware, tools): MIT or 0BSD.
- `gba_bios.bin` and any disassembly artifacts are **git-ignored** and never distributed.
