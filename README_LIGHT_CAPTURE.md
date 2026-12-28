# Experimental opt-in light capture (private worktree)

Base 889d12ab30915cdc1c5a421e8ea9bd89ca0319b8, winter/light-next, F:\StarAtlas-KO-Light-Next.
No dependency changes; existing F:\StarAtlas-KO\.venv is reused. Worktree state and logs are isolated; do not run two instances on port 18765.
Default --capture-preset original retains the original scheduler. Explicit --capture-preset light only affects GPU overlay.

## Manual trial, after closing other instance (not run in validation)

PowerShell from F:\StarAtlas-KO-Light-Next:

    New-Item -Type Directory -Force .\state\tmp | Out-Null
    $env:TEMP="$PWD\state\tmp"
    $env:TMP=$env:TEMP
    $env:PYTHONDONTWRITEBYTECODE='1'
    $env:AP_DISABLE_UPDATE_CHECK='1'
    $env:AP_DISABLE_WORKSHOP='1'
    $env:AP_LOG_DIR="$PWD\logs"
    & F:\StarAtlas-KO\.venv\Scripts\python.exe -B -X utf8 .\run_overlay.py --port 18765 --capture-preset light

Rollback: close trial, start normal main launcher, or choose --capture-preset original.
No automatic migration of production state. Back up and intentionally copy needed profile/progress only while main app is closed.

## Behavior and limits

- Active capture target 60ms; stable stationary no consumer 160ms; unknown consumer state stays conservative. 25ms control polls, bounded retries. Big map/editing delegate original.
- Stale guidance hidden on display copy after 250ms local freshness; cached frames never process or advance progress. Local receipt time is not producer sample time.
- Genuine boss/prompt visual probes required for light stationary empty-screen checks. Missing evidence never increments verification; auto-checks may be slower. No extra capture or provider added.
- GPS/radar/auto-verifier/sweep active consumers retained. Existing detector thresholds unchanged.
- Existing CV engine side effects before the post-CV binding check are not reversed.
- Actual FPS, CPU/GPU, real-game latency and misses are unmeasured. No game account safety guarantee. No memory/packet/input instrumentation.

## Offline tests (no app launch or OS capture)

    & F:\StarAtlas-KO\.venv\Scripts\python.exe -B .\tests\verify_capture_cadence.py
    & F:\StarAtlas-KO\.venv\Scripts\python.exe -B -m unittest discover -s tests -p '*localization_ko.py' -v

2026-12-28: 49/49 synthetic and mocked capture/GPS tests, 19/19 Korean localization tests passed from actual worktree.

## Opt-in staging texture reuse (Guide comparison follow-up)

When `--capture-preset light` is selected, the native GPU compositor retains one
bounded packed-ROI staging texture for the current viewport size/device instead of
reallocating on every ordinary/probe frame shape change. The original preset is
unchanged. No new provider, pixel crop, frame rate, detector, or capture API.
The larger capacity is retained, but requests map/read only requested rows and
slices, copied before Unmap; old probe bytes are not exposed on non-probe frames.
Viewport resize and device teardown reset capacity; failed growth aborts capture
without overwriting the old texture. Maximum dimensions are bounded by viewport
width, three viewport heights, and D3D11 dimension limit.

Nominal 2560x1440 ordinary staging is 376x350x4=526,400 bytes; packed probe shape
614x667x4=1,638,152 bytes. Retention adds ~1,111,752 nominal bytes vs ordinary
shape (driver/pitch ignored). Actual workload alloc counts, latency, GPU/CPU/FPS
not measured. In a synthetic 20-request alternating shapes test, original needs
20 allocs, reusable capacity needs 2. This is not an FPS claim.

Offline verification: tests/test_roi_staging_reuse.py 7/7 mocked pixel/allocation
tests, tests/verify_capture_cadence.py 49/49 regression tests. No game/OS capture,
GPU, or app run. Both normal downsample and map-exit full ROI paths checked using
padded row pitch and intentionally contaminated stale bytes.

## Integrated candidate validation

Base: 889d12ab30915cdc1c5a421e8ea9bd89ca0319b8. Cherry-picked probe guard,
cadence, and ROI reuse; only run_overlay.py argument merge needed. Both
capture visibility and performance flags remain distinct:
- `--capture-visibility pc` or `--capture-visibility moonlight` forces startup
  visibility; omitted uses the candidate's own saved visibility.
- `--capture-preset original` remains default.
- `--capture-preset light` explicitly enables light cadence, genuine probe guard,
  and ROI capacity reuse. No persistent automatic opt-in added.

A candidate-only shortcut Start-Korean-Light.cmd reuses the existing sibling
main venv when no local venv exists. It refuses to launch while port 18765 is
listening, disables updates/workshop for the benchmark, and uses separate
candidate state/log/temp folders. Do not start it until the main app is closed.
The manual command above is equivalent; append `--capture-visibility moonlight`
for an intentional remote capture trial.

Actual merged worktree CPU/mock tests: ROI 7, core cadence/capture/GPS 49,
Korean localization 20, exhaustive Korean 8, capture visibility 8, workshop
access 8, region planner 16, region import service 7: total 123 passing.
No real app/game/GPU capture or benchmark run.

## Latest-based isolated candidate

This worktree starts from 3166780 (including Korean UI, local public-route catalog,
Vibe progress import, region import), plus the reviewed Light history through
225a1c5. The original application and profiles are untouched. Original capture
preset remains default; Light is opt-in. The reviewed probe guard, adaptive
cadence, ROI capacity reuse, capture mode labels and contiguous fresh-fix GPS
protection are retained. The local route catalog and progress-import modules
remain byte-identical to the base.

The redundant atlas retention fix removes 36 MiB of unique retained image-array
bytes at actual asset dimensions: four unused color copies and one unused
full-resolution city terrain. It retains the exact grayscale decode conversion,
SIFT descriptors, HD detail, cold matching and observation membership guard.
This is a direct array accounting estimate, not measured process RAM reduction.
The small original/staged synthetic CPU fixture passed exact array and SIFT
comparison separately; latest candidate full runtime benchmarking remains pending.
The earlier measured Light vs original tests do not include this retention change.
Do not launch concurrently with the main application or copy live profile state.
