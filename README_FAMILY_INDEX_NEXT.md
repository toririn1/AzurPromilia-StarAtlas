# Optional local verified family index (source-only candidate)

The EasyRoute builder still works with its two verified fallback families (Nightfall and Phantomfly) and ordinary species search. To discover more audited families, use **추가 계열 목록 불러오기** and select the already-authorized local family-index-local.json file. No file is distributed with this source. A previously validated explicitly selected path is remembered only in the app's own optional preference. It is revalidated when the route dialog is opened, never parsed at application startup or in the background. Use 해제 to clear the preference and revert to ordinary species/fallback cards; already chosen exact targets remain user selections.

This build accepts only the independently audited local index SHA-256:
1153eec9d6ae9be0427fd439cb7809f51127bf1b4bd57841c8721e2cb888eafb

The source map and Kibo manifest text asset hashes must also match the index (exact bytes or exact LF normalization of Git CRLF checkouts). The loader independently joins the hash-verified static raw POI capture.entries pet IDs against current canonical loaded POI IDs, category and region. It verifies each family member list, ordinary/lower/boss sets and per-region counts; rejects any mismatch atomically. Unknown or modified index versions are rejected rather than guessed. No source Vibe metadata or third-party family database is newly bundled or published; no network.

Validated local source: 55 nonambiguous field families, 997 unique ordinary candidate points, 867 lower-stage points. The list only contains reviewed field families. No-field/egg-only or ambiguous aliases are held out; a missing match is not proof of egg-only acquisition or no current spawn. Generic species search remains available; no guessed family chain. Ordinary final-form points may exist; when lower-only differs from all ordinary, separate cards are shown. Boss category remains separate. Empty search exposes audited family cards before species, member and final name searches are supported. Static candidate coordinates, not actual live/shiny guarantees, and no automatic movement.

Tests:
python -B -m unittest discover -s tests -p test_local_family_index.py
Synthetic six cases cover exact join, wrong category/region/IDs/count, duplicates, invalid untrusted file, preference, and CRLF-only normalization. Optional seventh real fixture test runs if STARATLAS_LOCAL_FAMILY_INDEX is set to the authorized local file; tests all 55 and representative Waterking, Fireking, Nightfall, Phantomfly recommendation sets. No active route/progress state changed. No release data bundled, no deployment/push.
