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

Open 연결·문제 해결 → 게임 연결. In 대상 게임 창, keep 로컬 자동 인식 for a game running on this PC (including OBS or Moonlight streaming); choose 게임 창 직접 선택 only if the remote/cloud game window itself must be recognized. In 화면 공유 방식 (이 PC), select 방송·원격 화면에 오버레이 표시 only when the overlay should appear in shared video, then restart using the normal launcher to apply the saved preference. Normal PC mode uses the original OS-dependent capture policy (Win10 DXGI / Win11 WGC) and capture exclusion. `Start-Korean-Moonlight.cmd` explicitly invokes upstream `--record-demo` for a share-visible overlay, using target-window WGC or window-only PrintWindow fallback. A normal Windows 10 WGC yellow border may appear. No OS border suppression or live display-affinity workaround is added. See [README_CAPTURE_VISIBILITY.md](README_CAPTURE_VISIBILITY.md).

## Safety, data and licenses

The application uses screen-image recognition and normal Windows capture/overlay APIs, not game process-memory access, packet interception, DLL injection, anti-cheat evasion or automated game input. It does not modify game assets/settings. This is not a promise of game-provider approval or account safety; users are responsible for complying with current game terms.

Keep `.venv/`, `state/`, `logs/`, personal backup/export files, private route catalogs and credentials out of commits and public archives. Public-route and progress import tools do not require publishing these local files. Review any distribution separately: the upstream MIT license applies to its source code, not automatically to all game maps, icons, third-party route databases or other bundled assets. Pretendard and NanumSquareRound font notices and source metadata are retained under `ap_map_overlay/static/assets/fonts/` (SIL OFL 1.1). An independently distributed binary may also have dependency-license obligations.

The local build has earlier off-game regression evidence for GPS, localization and imports; full validation is version-specific and should not be inferred from a previous build. Performance experiments are tracked separately. No game FPS or anti-cheat guarantee is made.

## Portable distribution checklist / 다른 PC 배포 전 확인

This source candidate is not a release artifact. The source launcher does not automatically elevate. Run in a user-writable folder on any drive, keep the folder structure intact, and do not copy another user's state directory. The existing upstream standalone binary builder still requests Administrator because the original Windows hotkeys may not work against elevated game windows under UIPI; a normal-user binary and elevated-game compatibility require separate real Windows validation. Do not treat elevation as a requirement for every player or force it from the source launcher. No binary build was performed for this change.

- Use a clean checkout, the documented Python 3.12 x64, exact locked dependency wheels, and temporary/build folders under your chosen workspace; do not copy a virtual environment built on someone else's drive. For a standalone build, first verify its separate build-tool versions/licenses.
- Validate `python -B scripts/build_release.py --check` and the public manifest test, preserving the static Korean JSON/assets, all required maps, the original MIT notice, font source/OFL notices and release docs. The check validates resources, not public redistribution rights. See [ASSET_ATTRIBUTIONS.md](ASSET_ATTRIBUTIONS.md). Asset and dependency rights review must be completed before public distribution. Keep the source and corresponding dependency licenses/install instructions available as required.
- First launch on a fresh local profile. No user-specific path, ID, route catalog, progress history, diagnostic ZIP, private index, terrain folder or credentials should be required. The direct route builder supports its two reviewed fallback families and static species search. Ordinary static farming points, daily chest candidates and existing lawful built-in presets can work without an imported catalog. An empty shared-route list is expected until a user selects a compatible local list; expanded family/terrain advice is optional and must clearly fall back when files are unavailable. Do not include externally-derived private data in a public package.
- Offline operation: loopback-only web service (127.0.0.1), workshop off by default, no automatic binary download/install. Korean source launchers explicitly disable automatic checking; both service URLs in source are empty. Do not configure an upstream update endpoint for a Korean fork. Update checks send app version only, no persistent installation ID. No verified fork release channel is configured. Original author web links are attribution, not an automatic upgrade channel.
- Clean-machine acceptance remains outstanding: Windows 10/11 non-admin and elevated-game hotkey combinations; 1080p125/150 and smaller windows; no Python installed for standalone executable; paths with spaces, non-ASCII and a different drive; port conflict; fresh/no optional data start, chosen local file import, progress save, quit/uninstall with no unwanted changes. Confirm actual PE manifest, Qt DLLs, Korean fonts/resources, dependency-license documents and source reproducibility. Test dismissal and rollback of manually chosen diagnostic output; camera diagnostics default to user Documents only as a suggestion and never save a file without the chooser confirmation. The app does not upload the archive; a chosen folder may independently sync according to the user's OS configuration. Local deployments may explicitly restrict the allowed diagnostic destination drive using AP_DIAGNOSTIC_DRIVE=F:; portable defaults have no F: requirement.

## Local companion API
The companion web dashboard is an HTTP service for this PC only. Use a direct
`http://127.0.0.1:18765/` or `http://localhost:18765/` URL (the actual configured
port). Do not expose it through reverse proxies, port forwards or tunnels.
Non-read HTTP calls from an intentionally invoked local CLI need
`X-StarAtlas-Local: 1`; for example, add
`-Headers @{'X-StarAtlas-Local'='1'}` to an authorised PowerShell request.
Browser dashboard calls add this non-simple header automatically. Foreign
Host/Origin, cross-site API requests and proxy forwarding headers are rejected.
This is browser CSRF/rebinding protection, not authentication against software
running on the same PC. The separate host-launched MCP stdio interface is
unchanged; it does not call this HTTP API.

## Update checks and distribution
New installs start with update checks disabled. Existing preferences are retained,
but there is no verified fork release channel configured, so no update request or
download link is active. The author Bilibili link is attribution, not this fork's
release page. A future reviewed release must set the exact HTTPS endpoint and
release page in source; arbitrary environment endpoint overrides are ignored in
frozen builds. Source developers may explicitly set
`AP_ENABLE_DEV_UPDATE_CHECK=1` and `AP_UPDATE_CHECK_URL` for a test endpoint
(HTTPS, or HTTP only on loopback); this does not create a trusted download link.
Checks send app version only, no persistent installation ID. Automatic checks
continue to respect the saved preference and AP_DISABLE_UPDATE_CHECK. No
automatic download, installation or execution is performed.

## 내 경로 저장

추천 경로나 직접 만든 경로를 저장할 때 처음에는 폴더를 직접 고릅니다. 기존 목록이 열려 있으면 현재 목록의 상위 폴더가 표시되어 ‘이 위치에 저장’ 또는 ‘다른 폴더…’를 선택할 수 있습니다. 저장할 때마다 새 목록 복사본을 만들며 기존 목록, 진행도, 현재 안내는 변경하지 않습니다. 취소하면 저장하지 않습니다.

## Route file exchange

In the native saved/shared route list, choose a route and export its StarAtlas JSON file. On another installation, use the route file import button and choose the StarAtlas format (one or up to 16 files, combined 8 MiB, at most 200 routes and 100,000 points). The complete canonical payload, original attribution, explicit breaks, and manual-warp metadata are preserved. Exact duplicate payloads are kept; differing payloads with the same source/ID/version are flagged as conflicts, never overwritten. The app first previews changes and creates a separate local catalog copy only after approval. It never starts guidance, changes progress, publishes or uploads. Manual-warp metadata must match the local static map, and the player must separately confirm their own unlocked destinations before starting guidance. External Guide/Vibe adapters are still file-only and do not imply an official reciprocal export or live sync. Do not share third-party route files without permission.


### 가이드 경로 가져오기: 기준 지도 위치 기억

가이드 공개 경로 목록 JSON을 직접 제공한 경우, 처음에는 이미 보유하고 있는 검증 기준 지도 두 파일(`guide-map-data.json`, `atlas-static-catalog.json`)이 필요합니다. **다음에도 파일 위치 기억하기**를 체크하고 경로 미리보기로 진행하면 앱은 선택한 경로와 검증 해시만 기억합니다. 이후 같은 파일은 자동으로 유효성을 확인하므로 두 번의 파일 선택창을 거치지 않아도 됩니다. 변경·이동·삭제 또는 다른 버전의 파일이면 해당 항목을 다시 선택하세요. 기억 체크를 해제하고 정상 변환하면 기존 설정을 지웁니다.

참조 파일 자체를 복사하거나 배포하지 않으며, 일반 설치에는 포함하지 않습니다. 기준 파일이 없는 경우에도 StarAtlas 자체 JSON 및 기존 Vibe 사용자 카드 JSON 가져오기는 별도로 사용할 수 있습니다. Vibe 파일은 공식 내보내기 기능을 제공한다는 뜻이 아니며, 어느 형식도 계정 로그인, 비공개 API, 백업 코드 조회, 온라인 동기화 또는 자동 안내 시작을 수행하지 않습니다.

## 게임 위 지도 (개발 후보)

- 네이티브 제어판 실행 시 F9로 게임 위 지도를 열고 숨깁니다. 기존 웹 지도는 트레이의 웹 지도 메뉴로 열 수 있습니다. 웹 제어판 모드의 F9 동작은 유지됩니다.
- 게임 위 지도는 제목 표시줄과 별도 작업표시줄 버튼이 없는 도구 창입니다. 기존 컬러 지도 원본이 있는 지역은 표시 전용 컬러 지도를 사용하고, 인식용 흑백 자료는 변경하지 않습니다. 하우징은 컬러 원본이 없으면 기존 흑백 지도로 표시합니다. 축소 모드에서는 지도만 표시하고 마우스를 올리면 지도 안에 조작 메뉴가 겹쳐 나타납니다. F9는 기존 전역 단축키와 독립적인 25ms UI 입력 확인으로 처리하며 게임 캡처와 분리됩니다. 상단 '지도 · F9'를 끌어 이동하고 ×로 숨깁니다. 축소 모드는 게임 포커스를 유지하도록 설계되었으며, 확장 모드에서 검색 등 입력을 사용할 때는 포커스가 이동할 수 있습니다.
- 전체 지도와 게임 위 지도는 같은 창과 지도 필터, GPS 및 완료 기록을 사용합니다. 축소 지도에 마우스를 올리면 휠과 +/− 확대·축소, 위치 추적, 불투명도, 모든 지역의 전체 키보/채집물 선택 및 해제, 개별 종류, 일반 지점 필터, 완료 숨기기를 제어판 없이 조작할 수 있습니다. 지점을 클릭하면 같은 지도 내에서 안내/완료 버튼이 표시됩니다.
- FloatingNav 시험 실행은 일반 게임 화면과 M키 지도에 작은 StarAtlas 메뉴를 표시합니다. 지도, 모든 지역 필터, 추천/내/공유 경로, 안내 일시정지·다음·중지, 게임 화면 표시, 알림, 자동 체크와 기록 기능을 메뉴에서 직접 이용합니다. 추천 경로 등은 기존 전용 편집 창을 열며, 전체 기록·프로필·진단 등 상세 기능은 제어판으로 연결됩니다. 게임 연결과 트레이/메뉴 준비가 되면 첫 제어판을 숨기며, 미연결 또는 메뉴 준비 실패 시 제어판을 유지합니다.
- 클릭 통과를 누르면 지도 창의 마우스 입력을 잠급니다. F9로 숨긴 후 다시 열거나 트레이의 전체 지도를 선택하면 잠금이 풀립니다. 지도 숨김/닫기는 경로 안내를 중단하지 않습니다.
- 다음 목적지까지 점선과 수평 직선 거리를 표시합니다. 지형을 고려한 실제 이동 경로나 수집 완료를 의미하지 않습니다. 위치 미인식 및 순간이동 지점에서는 직선 안내를 표시하지 않습니다.
- 현재 위치/경로 갱신은 기존 제어판 갱신(250ms)과 인식 결과를 사용하며 추가 캡처나 추적 스레드를 시작하지 않습니다. 숨긴 창은 갱신하지 않습니다.
- Windows 실제 클릭 통과, 게임 포커스, 화면 공유, 실게임 프레임타임 검증은 별도 필요합니다.

### ?? ?? ?? ? GPS ?? ?? (?? ??)

FloatingNav ???? ?? ?? ?? ??? ??????. ?? ?? ????????? ???? ?? ??? ?? 3? ?? ??? ???? ??? ??? ???? ?? ?? ??? ????. ???? ?? ??? ? ??? ??? ???? ??? ???? ?????. ? ???? ?? ??? ?? ?? ???? ??? ??? ?????. ?? ??? ? ????, ?? ??? ?? ??? ???? ?? ??? ???? ????. ?? ?/??/???/?? ??? ?? ??? ?? ??? ??? ????.

### ??? ?? ?? ?? ?? (?? ??)

??? ?? ?? ? ?? ??? ?????. ??? ???? ????? 25? ?? ??? ??? ?? ?? ??? ?? 80ms? ????, ???? ? ?? ? ?? ?? ?? ??? ?? ?? 240?? ??? ???? ?????. ?? ??? ???? 82%? ?????. ?? ??, ? ??? ? ?? ??? ??? ?? ???? ?????. ? ??? ?? ???? ?? ?? ???? ??? ????.
