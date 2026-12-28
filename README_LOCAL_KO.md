# StarAtlas Korean localization / 한국어 현지화

Unofficial Korean localization and practical local-workflow improvements for StarAtlas v1.2.0.
Upstream: [hikari1995/AzurPromilia-StarAtlas](https://github.com/hikari1995/AzurPromilia-StarAtlas/tree/08e5f5e3654d64588c72a1bc51093aa15a8e8767).
The original author and MIT source-code license are preserved. Korean translation by Hatsune Miku.
This is not an official game publisher or upstream release.

## 설치 및 실행 / Installation

Windows x64, Python 3.12 x64. From the source checkout, open PowerShell in the project directory:

```powershell
New-Item -ItemType Directory -Force .\state\tmp | Out-Null
$env:TEMP = (Resolve-Path .\state\tmp).Path
$env:TMP = $env:TEMP
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary :all: --no-cache-dir -r requirements-windows-py312.lock.txt
```

The dependency lock contains exact wheel hashes for the supported Windows Python 3.12 environment. Keep the required upstream map and static assets in their documented project locations. Close any other StarAtlas instance, then run `Start-Korean-Local.cmd`. It uses the local virtual environment, avoids an extra console, and disables automatic update checking. If overlay or hotkey permissions require elevation, use the normal Windows Run as administrator option; the launcher does not automatically elevate. Do not run two instances on the same port (18765).

- 한국어 표시: 원본 ID, 좌표, 검색·필터 키는 그대로 유지하고 표시명만 별도로 현지화합니다. 확인되지 않은 이름은 원문으로 남겨 둡니다.
- 공유 경로 목록: 사용자가 직접 선택한 로컬 카탈로그의 검증된 경로를 미리보고, 명시적으로 승인한 경우에만 안내를 시작합니다. 경계 또는 원본 좌표 불일치 경고가 있으면 미리보기만 허용합니다. 외부 POI 연동 없이 좌표로만 안내하는 선택을 별도로 확인합니다.
- 진행도: Vibe 등 지원되는 로컬 내보내기 파일 및 지역 탐사 기록은 미리보기와 검증, 명시적 확인 및 백업을 거쳐 적용합니다. 기존 게임 계정 정보나 개인 경로가 소스에 포함되는 방식이 아닙니다.

## Workshop / 창작마당

Workshop network access is **off by default** until changed in the desktop hub. Public mode permits only public list/detail GET requests, without an installation ID, authentication, route uploads or download-counter POSTs. IP address and search terms still reach the public service. Share mode requires a deliberate additional opt-in for the existing explicit publish/manage controls; nothing is automatically uploaded. Set `AP_DISABLE_WORKSHOP=1` to disable requests regardless of the saved preference. See [README_WORKSHOP_ACCESS.md](README_WORKSHOP_ACCESS.md) for details. Automatic update checking remains disabled by the Korean launchers.

## Moonlight / recording mode

Choose the capture/visibility mode in the desktop hub and restart using the normal launcher to apply the saved preference. Normal PC mode uses the original OS-dependent capture policy (Win10 DXGI / Win11 WGC) and capture exclusion. `Start-Korean-Moonlight.cmd` explicitly invokes upstream `--record-demo` for a share-visible overlay, using target-window WGC or window-only PrintWindow fallback. A normal Windows 10 WGC yellow border may appear. No OS border suppression or live display-affinity workaround is added. See [README_CAPTURE_VISIBILITY.md](README_CAPTURE_VISIBILITY.md).

## Safety, data and licenses

The application uses screen-image recognition and normal Windows capture/overlay APIs, not game process-memory access, packet interception, DLL injection, anti-cheat evasion or automated game input. It does not modify game assets/settings. This is not a promise of game-provider approval or account safety; users are responsible for complying with current game terms.

Keep `.venv/`, `state/`, `logs/`, personal backup/export files, private route catalogs and credentials out of commits and public archives. Public-route and progress import tools do not require publishing these local files. Review any distribution separately: the upstream MIT license applies to its source code, not automatically to all game maps, icons, third-party route databases or other bundled assets. Pretendard and NanumSquareRound font notices and source metadata are retained under `ap_map_overlay/static/assets/fonts/` (SIL OFL 1.1). An independently distributed binary may also have dependency-license obligations.

The local build has earlier off-game regression evidence for GPS, localization and imports; full validation is version-specific and should not be inferred from a previous build. Performance experiments are tracked separately. No game FPS or anti-cheat guarantee is made.
