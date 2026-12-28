# Experimental opt-in Light capture / 경량 캡처 실험

This is a separate development candidate, not a production release.
The program still defaults to `--capture-preset original`; selecting Light explicitly changes the native GPU overlay capture cadence. No new dependency or capture provider.
This candidate combines Korean source build 3166780, reviewed Light history through 225a1c5, and the redundant atlas-retention change at 3361e0e. Recent Korean UI, local public-route catalog, Vibe progress import and region import features are retained. The combined candidate has **not completed its own regression pass or been deployed**.

## Manual trial / 실행

Install the local Windows Python 3.12 x64 environment as described in [README_LOCAL_KO.md](README_LOCAL_KO.md). Use a separate checkout and local state without importing live profiles. Close other StarAtlas instances before using the default port 18765.

PowerShell from this checkout:

```powershell
New-Item -ItemType Directory -Force .\state\tmp | Out-Null
$env:TEMP = (Resolve-Path .\state\tmp).Path
$env:TMP = $env:TEMP
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:AP_DISABLE_UPDATE_CHECK = '1'
$env:AP_DISABLE_WORKSHOP = '1'
$env:AP_LOG_DIR = "$PWD\logs"
& .\.venv\Scripts\python.exe -B -X utf8 .\run_overlay.py --port 18765 --capture-preset light
```

The optional `Start-Korean-Light.cmd` shortcut uses the checkout's local virtual environment or an existing sibling installation named `StarAtlas-KO`, refuses when port 18765 is already listening, uses separate temporary/log folders, and disables updates/workshop during a trial. Normal capture visibility selection remains separate: `--capture-visibility pc` or `moonlight` explicitly overrides the saved preference for that session. Roll back by closing the trial and starting the original preset. Do not automatically migrate or merge production progress.

## Light behavior and trade-offs

- Active capture target 60ms; stable stationary with no active consumer 160ms; unknown consumer state stays conservative. 25ms control polls, bounded retries. Big map/editing retains original scheduling.
- Hide stale guidance on display copy after 250ms local freshness. Cached frames do not process or advance progress. Local receipt time is not source sample time.
- Require genuine boss/prompt visual probes before Light stationary empty-screen verification. Missing evidence never increments verification; some auto-checks may take longer. No extra capture provider.
- GPS, rare-Kibo radar, verifier and sweep consumers remain supported. Existing detector thresholds are unchanged. Existing CV side effects before the post-CV binding check are not reversed.
- Contiguous fresh position evidence is required for inferred GPS flyby, to prevent stale/coasting samples from advancing checkpoints.
- A bounded packed-ROI staging texture is reused for a viewport/device rather than repeatedly reallocating ordinary/probe shapes. Only requested rows/slices are returned, with ownership secured before Unmap. Resize/device teardown resets capacity. The original preset's ROI allocation behavior is unchanged.
- Nominal 2560x1440 ordinary ROI: 376x350x4 = 526,400 bytes; packed probes: 614x667x4 = 1,638,152 bytes; reusable capacity holds approximately 1,111,752 extra nominal bytes ignoring driver pitch. Synthetic alternating 20-request mock: 20 allocations originally versus 2 using reuse. This is a mock allocation result, not an FPS measurement.

## Redundant atlas retention change (3361e0e)

Four unused BGR references plus one unused full-resolution city terrain array no longer remain retained: **36 MiB** of direct array bytes at the actual asset dimensions. Gray conversion, HD detail, cold matching, SIFT descriptors and observation guard are retained. A separate tiny synthetic CPU fixture gave exact matching arrays, SIFT descriptors/keypoint data and sample FLANN results. This is structural array accounting, **not an observed process RAM reduction**. The integrated latest candidate still needs its own regression and live measurement.

## Earlier measurement — not a general benchmark

A stationary, standalone matched comparison on the older Light revision 225a1c5 recorded total-machine CPU approximately **6.25% original → 2.49% and 2.66% Light** in two trial windows. Known-position observations remained 25/25 and 31/31 in those trials. Dedicated GPU memory was approximately 116 MB and private process memory roughly 960 MiB, with no material change in that comparison. These are case-specific measurements, not a result for this latest combined candidate or evidence of actual game FPS improvement. Movement, loading/teleport, map pan, sustained sessions, other hardware and OS capture modes require separate benchmarks. No guarantee of anti-cheat approval or account safety is implied.

## Offline regression status and reproducible checks

 Earlier Light history based on 889d12a passed 49 mocked capture/GPS tests, 7 mocked ROI tests, and related localization/visibility/workshop/region tests (123 total on that older integrated candidate). These results are historical, not a claim of a new pass on 3361e0e. The following commands are available from the current checkout when the game and other resource-sensitive workloads are closed. They use CPU/mocks only; do not start the app.

```powershell
& .\.venv\Scripts\python.exe -B .\tests\verify_capture_cadence.py
& .\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_roi_staging_reuse.py' -v
& .\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_gps_fresh_fix.py' -v
& .\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_route_catalog.py' -v
& .\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_exact_route_import.py' -v
```

Do not include heavy full-resolution latency or actual capture benchmarks in a lightweight regression run. Keep user profiles, route catalogs, logs, temporary files and virtual environments local and outside public commits. The performance candidate remains image-only; no game-memory access, packet interception, DLL injection, security bypass or input automation has been added.
