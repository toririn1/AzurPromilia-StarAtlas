# Shared route imports (source-only candidate)

This branch adds an explicit **공유 경로 JSON 가져오기** action in the public-route catalog. It does not connect to external services, poll for updates, import completion data, interact with the game, or start navigation.

* **Promilia Guide:** manually supplied public list JSON plus the exact pinned map and StarAtlas catalog reference files. Supported list schema is the verified public GET response or its sanitized local snapshot. Original title, display author, route ID, source URL, version, ordered source UV and break markers are retained. Unresolved or moved Guide markers and polygon warnings remain review-only. The actual authorized 125-route fixture yielded 3,544 points / 79 segment breaks, 109 geometry-checked routes and 16 review-required; none rejected. No live refresh or automatic GET is implemented. No third-party data is included in this branch.
* **Vibe 4.8.7:** a user-provided public card JSON object or array, verified schema and valley/felis native 8192 pixel frame. No official standalone export or direct route-sharing URL was found, so the supplied card is **not** obtained by a hidden network call. Author/ID are only supplied attribution; source URL is the generic Vibe page. Existing source marker IDs are retained as source metadata, never associated with native completion. Exact source order and teleport breaks are preserved; no loop closure inferred. Only synthetic Vibe fixture parsing was tested, no actual user-shared route export obtained.
* Import previews additions, revisions, same-identity geometry and review flags, and conflicts. Existing versions are not replaced. Explicit save creates a separate private combined catalog snapshot in a user-selected directory, leaving the selected source catalog untouched. New catalog opening only changes local selection, not active route or completion. The ordinary route activation confirmation remains separate.
* Limits: 8 MiB/file, 200 Vibe cards per file, 100,000 points total; snapshot row cap 1,000, payload bytes 64 MiB, unique directory, route/index canonical validation and no overwrite. Guide conversion uses exact SHA-pinned references. Unknown schemas/regions/references are rejected rather than guessed.

Guide reference hashes:
- guide-map-data.json: 14453041c64ae37ba36225cf7d99371132decb4ef9df85d8b4225a8f4b171a83
- atlas-static-catalog.json: 01a20c1c5025c842723a932c7197a392e2933b1d6a4acbf0a7d8150ba358d325

The files are local user-provided inputs; no private paths or route contents are bundled. Keep original attribution and use as private reference, not redistribution without permission. GUI smoke deferred while game running; pure tests and compile only. This candidate has not been released, pushed, deployed, or launched.

Future convenience: remember previously selected and hash-validated Guide/StarAtlas reference paths only after a successful import, then prefill when opening this dialog. Never scan background or hardcode local paths.

## Regression tests
From the repository root, run:
```text
python -B -m unittest discover -s tests -p test_vibe_shared_routes.py
python -B -m unittest discover -s tests -p test_guide_shared_import.py
```
The nine Vibe/snapshot cases use only synthetic in-memory cards and temporary local catalogs. The ten Guide cases skip if GUIDE_SHARED_FIXTURE_ROOT is unset. When independently authorized reference fixtures are available, set this environment variable to their directory with public-routes-guide/guide-public-list.json, interop-guide-preview/guide-map-data.json, and interop-guide-preview/atlas-static-catalog.json. The tests perform no network access.
