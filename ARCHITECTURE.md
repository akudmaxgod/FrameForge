# Architecture record

Date: 2026-09-16. Status: local inference path validated on the target RTX 3070 8 GB machine.

The v2 plan is the product reference. The application uses a Python domain/service layer, SQLite WAL storage, a durable single GPU queue, a loopback-only HTTP adapter, and a plain browser interface. The UI stays intentionally simple while the functional build stabilizes.

The app owns both inference processes. It starts a bundled llama.cpp server for structured story analysis and ComfyUI for image generation, never at the same time. This keeps peak VRAM within the 8 GB target. The llama.cpp endpoint uses a per-process random API key; application, ComfyUI, and llama.cpp bind only to loopback.

Scene source evidence is not copied freely by the model. The story is split into exact source segments, the constrained JSON schema requires a segment ID, and the application resolves that ID back to the exact original substring before domain validation. A small-model wardrobe shape error is corrected only when its value exactly matches a declared wardrobe description; ambiguous output still fails validation.

Image jobs use FLUX.2 klein 4B distilled through real ComfyUI nodes. GGUF loaders are the only custom-node dependency. Workflow input names and installed model choices are checked against `/object_info` before submission. Queue reconciliation prevents blind resubmission after connection loss. A technically successful image still requires human selection before final export.

Automatic analysis accepts up to 160,000 characters. It partitions exact source segments into bounded model calls, allocates the requested scene count proportionally, merges character and wardrobe records deterministically, and validates the combined result against the original story. Real text analysis, a 1024×576 image, and process switching have been exercised locally; a full 20,000-word GPU acceptance run and character-consistency review remain outstanding.
