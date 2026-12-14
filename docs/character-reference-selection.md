# Character reference selection

`detail.characters` is the complete registry and retains historical media and IDs.
`character_reference_ids` contains DB UUIDs of physical participants in current scene revisions, filtered by mode policy. `character_usage` records scene membership; ambiguous links appear in `character_selection_issues`. Selection is derived on read, without schema migration or reanalysis.

Presence uses the domain resolver after resolving UUID, cast_id, name and aliases. Explicit IDs establish identity even if the summary uses a role or initials. Ambiguous aliases cannot pick an arbitrary person. Scene edits that change names replace stale ID links. No surname, role=minor or target-count filter exists.

The main character UI, automatic portrait manifest and reference requirements use this selection. The complete registry stays accessible separately and in the scene editor. Missing portraits block only physical participants; dynamic has no location/prop requirements and illustration has no permanent references.

`manifest.characters` and `locked_characters` are automatic selections. `manual_characters` contains only other explicitly queued casting requests. Bridge 0.1.75 consumes this separate list; older bridges already consume the corrected automatic list. GET /api/characters/{id}/prompt allows manual prompt copying independently of automatic manifest membership. Uploads, existing portraits and past snapshots are preserved. Existing known_hashes remain available for media reconciliation.

No scene, portrait, pending job or cache is rewritten to update the list. The DeepSeek two-pass contract, prompts, cache version and camera/voice/import workflows are unchanged.
