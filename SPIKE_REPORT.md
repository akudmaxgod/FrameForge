# Technical spike report

Date: 2026-09-16  
Machine: Windows, NVIDIA GeForce RTX 3070 8 GB, 32 GB RAM  
Profile: FLUX.2 klein 4B distilled Q4_K_M, Qwen3-4B Q4_K_M, official klein VAE, 1024×576, four steps

## Verified results

| Run | Reference inputs | Latency | Lowest sampled backend free VRAM | Result |
|---|---:|---:|---:|---|
| Cold | 1 | 18.11 s | 2027 MB | 1024×576 PNG succeeded |
| Warm | 2 | 8.64 s | 2355 MB | 1024×576 PNG succeeded |
| Warm | 3 | 10.70 s | 2112 MB | 1024×576 PNG succeeded |

The three workflows used ordered native `ReferenceLatent` inputs and completed without OOM. The free-VRAM values are samples from ComfyUI `/system_stats`, not a precise allocator peak. Outputs are `SPIKE_REFERENCE_1.png` through `SPIKE_REFERENCE_3.png`; `SPIKE_REFERENCES_CONTACT_SHEET.png` places them together for review.

The no-reference application path also completed end to end: local structured story analysis, durable queue submission, ComfyUI generation, image decode, dimension check, hashing, metadata, and asset persistence. A cold no-reference frame took about 15 seconds after backend startup. The official Apache-2.0 BFL VAE was then substituted and another 1024×576 generation passed.

A real 20-scene no-character landscape batch completed with 20/20 successful 1024×576 PNGs. The computer restarted after 11 frames; on the next run the durable queue reconciled the interrupted provider request, used its single bounded retry, generated the remaining nine frames, and exported a 24,889,548-byte ZIP. `ACCEPTANCE_20_SCENES.zip` contains ordered images, per-result metadata, thumbnails, `manifest.json`, and `contact_sheet.png`; the latter is also saved as `ACCEPTANCE_20_CONTACT_SHEET.png`.

Bundled backends and active models occupy about 12.37 GB. Model hashes and provenance are in `MODEL_MANIFEST.json`.

## Still required for the full plan acceptance

- Windows CUDA sysmem fallback was not toggled at the OS/driver level, so the required enabled-versus-disabled comparison is not yet measured.
- The three-reference run proves technical execution, not identity quality: it reused one boat reference. Two distinct recurring people, wardrobe changes, paired scenes, identity scoring, and blind review are still required.
- Klein base 4B was not downloaded or compared. No distilled-versus-base quality decision has been made.
- A full 20,000-word analysis has not yet been run. Its bounded chunk/merge path is implemented and unit-tested, but the maximum-size GPU run remains separate evidence.
