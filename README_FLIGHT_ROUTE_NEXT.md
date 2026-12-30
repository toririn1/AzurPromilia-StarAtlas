# Optional flying route order advice (source-only candidate)

This branch adds **비행 비용 참고** to the existing manual AI-route dialog. It is off by default. The ordinary AI and MCP draft import flow remains unchanged. Choose a region and explicit static point filter; flying mode has a hard cap of 30 goals (no silent dropping), up to 8 explicit independent segments. Existing AI alias format and manual copy/paste remain; no direct LLM connection, network service or automation.

Choose the previously authorized local terrain folder if available. The exact pinned metadata, manifest, map projection and lossless 513×513 WebP hashes must match. Three outdoor maps are supported. The folder path is remembered in the app's own local preference only after the selected region passes validation. Raster bytes, metadata, third-party data and private absolute paths are not included in this candidate. The expected local reference filenames are guide-map-height-meta.json, height-raster-manifest.json and guide-h-100.webp / guide-h-101.webp / guide-h-200.webp. Native atlas metadata comes from the installed source's fixed native_atlas paths.

If no folder is selected or pinned data are invalid/unavailable, the dialog explicitly shows endpoint-only advice. Anchor y is a static point height, not terrain elevation. Positive ascent weight requires known anchor height; zero weight is explicitly selectable. Unknown corridor coverage remains excluded rather than silently clamped or assumed safe. The compact prompt adds sparse directed neighbor cost hints and anchor heights; limited by the existing 12,000-character cap, no raw IDs or height maps copied.

The cost is straight-line horizontal metres plus hypothetical positive climb weighted by an explicit coefficient (default 1, adjustable) and, when a verified raster is available, an assumed corridor clearance (default 5m, adjustable). This is a ranking proxy, not ETA, actual ascent, collision, flight permission or traversal guarantee. Corridor maximum includes sampled grid interpolation nodes and a guard, not subgrid obstacles, caves, actual flight capability or terrain mesh. Local optimizer preserves the AI sequence's first point in every segment, all goals and break positions. It may reorder within segments only; no inferred teleport/closing link. No detour/trajectory solving.

Preview compares AI original and local advisory order and costs, with raster peak/required-height proxy and endpoint slope magnitude when known. User may keep the original or explicitly select the alternative. If no complete raster-proxy route exists, original AI order remains a visibly unverified straight-line proposal; no goals silently omitted. Exact chosen point IDs remain resolved through the original static DB validation. Save creates a new private local catalog snapshot only after separate confirmation; prior catalog, active guidance, progress and game input unchanged. A local advisory route records weight, clearance assumption, terrain revision, original AI IDs and explicit choice; no actual route activation.

## Reproducible offline tests
```text
python -B -m unittest discover -s tests -p test_ai_flight_cost.py
python -B -m unittest discover -s tests -p test_guide_terrain.py
python -B -m unittest discover -s tests -p test_flight_route_support.py
```
Synthetic tests are self-contained. Optional fixture tests require STARATLAS_TERRAIN_FIXTURE_ROOT, with its manually authorized terrain-elevation-source/ pinned files and interop-guide-preview/atlas-static-catalog.json. No data are fetched or included. Actual authorized Felis example (8 points): endpoint cost 7601.18 to 3985.22 proxy units; raster cost on that order and local best both 4058.10, not a claimed extra improvement. One example took 0.0229s including raster load; not a live game/FPS/ETA benchmark.

No live application, GUI, GPU, game, network or host test was performed. GUI smoke deferred while game active. Source-only candidate, not deployed/pushed.
