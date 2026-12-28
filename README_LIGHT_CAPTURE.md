# Experimental opt-in light capture (private worktree)

Base a5363669ff3cbe75f31c17988955beb54f59f42f, winter/light-capture, F:\StarAtlas-KO-Perf.
No dependency changes; existing F:\StarAtlas-KO\.venv is reused. Worktree state and logs are isolated; do not run two instances on port 18765.
Default --capture-preset original retains the original scheduler. Explicit --capture-preset light only affects GPU overlay.

## Manual trial, after closing other instance (not run in validation)

PowerShell from F:\StarAtlas-KO-Perf:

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
