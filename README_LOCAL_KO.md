# StarAtlas Korean private local build
Upstream: v1.2.0 (08e5f5e3654d64588c72a1bc51093aa15a8e8767), MIT code license preserved.
Branch: winter/ko-local. No publication or push; original distributed app remains unchanged.
Run: Start-Korean-Local.cmd after closing the original StarAtlas. It uses the F-only .venv and starts without an extra terminal. If Windows permissions require elevation for overlay/hotkeys, use the normal Windows Run as administrator option; no automatic privilege escalation.
The launcher disables update checks and online workshop for this private build by default. It does not modify game settings or data. Use the standard image-only capture, never memory/packet/injection/input automation. No account-ban guarantee; official Korean terms https://m.nexon.com/terms/1503.
Dependency lock: requirements-windows-py312.lock.txt, exact official PyPI wheel hashes. Install into isolated Python 3.12 x64 environment with pip --require-hashes --only-binary :all: --no-cache-dir -r requirements-windows-py312.lock.txt, use F-only TEMP/TMP.
Localization: display aliases are additive, raw IDs, names, search/filter keys and route coordinates are preserved. Missing official aliases remain raw; source crosswalk/provenance and QA reports at F:\Temp\StarAtlas-review-20261228\ko-prep. Additional boss/subregion mapping under audit. No translation of unknown proper names without evidence.
Baseline tests: 22/22 original GPS and release-progress tests, 8/8 localization tests, 14/14 dependency imports; all off-game. Further UI/vision checks tracked separately.
 
## Moonlight / recording mode
Start-Korean-Moonlight.cmd invokes the existing upstream --record-demo option.
It uses target-window WGC (or window-only PrintWindow fallback) and an overlay-only
transparent layer visible to recorders, never desktop duplication with feedback.
Windows 10 may show the normal WGC capture border. The regular launcher retains
the original DXGI and capture-excluded behavior. Do not run both simultaneously.
