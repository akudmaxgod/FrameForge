# Build status

Date: 2026-09-16

## Implemented and verified

- Local Russian browser UI for projects, story analysis, casting, wardrobe references, LOCK, scene editing, queue control, review, and ZIP export.
- SQLite WAL data model with immutable scene revisions and locked character references.
- Durable one-job GPU queue, idempotent batch creation, restart reconciliation, timeout cancellation, and explicit failure states.
- Local Qwen3-4B structured analysis through an authenticated loopback llama.cpp process.
- Bounded multi-call analysis up to 160,000 characters, exact source-segment binding, requested 1–100 scene count, and deterministic character/wardrobe merging.
- FLUX.2 klein 4B distilled T2I and ordered 1/2/3 native-reference workflows through ComfyUI.
- Automatic VRAM process switching between text and image inference.
- PNG validation, exact dimensions, SHA-256, per-attempt metadata, human selection, ordered manifest, thumbnails, contact sheet, and ZIP export.
- Pinned runtime/model manifest and startup size verification; full SHA-256 verification through `Install.ps1`.
- 34 automated tests covering domain, database behavior, HTTP isolation, provider protocol, bounded backend-restart retry, cancellation, revisions, 20-scene export, contact sheet, and long-story chunk aggregation.
- Real GPU runs: structured analysis, official-VAE generation, 1/2/3-reference workflows, and a 20/20 scene no-character batch at 1024×576. The 20-scene run recovered after an actual computer restart and exported successfully.

## Evidence files

- `REAL_GENERATION_SMOKE.png`
- `OFFICIAL_VAE_SMOKE.png`
- `SPIKE_REFERENCE_1.png`, `SPIKE_REFERENCE_2.png`, `SPIKE_REFERENCE_3.png`
- `SPIKE_REFERENCES_CONTACT_SHEET.png`
- `ACCEPTANCE_20_SCENES.zip` and `ACCEPTANCE_20_CONTACT_SHEET.png`
- `SPIKE_REPORT.md`
- `MODEL_MANIFEST.json`

## Remaining acceptance work

- Run and visually score the plan's two full themes with two locked recurring people and wardrobe changes.
- Run the maximum-length story analysis on GPU; the bounded technical path exists, but the 20,000-word case has not been claimed as passed.
- Measure Windows CUDA sysmem fallback enabled and disabled, including reliable peak VRAM/RAM instrumentation.
- Compare klein base 4B against distilled only after downloading and licensing that separate profile.
- Add a second human reviewer or perform the delayed repeat review described in the plan before claiming identity-quality thresholds.

The build is usable for real projects now. The remaining items are quality/performance acceptance evidence; they are not reported as completed.
