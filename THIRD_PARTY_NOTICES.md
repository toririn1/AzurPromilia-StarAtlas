# Third-party notices review — incomplete; not a redistribution clearance

This candidate preserves the original StarAtlas MIT notice in LICENSE and attribution in ASSET_ATTRIBUTIONS.md. The app is an unofficial Korean fork, not a publisher-authorized release.

## Notices already present
- StarAtlas software: original © 2026 天之圣杯hikari, MIT, LICENSE.
- Pretendard and NanumSquareRound font files: SIL OFL 1.1, matching license and source metadata in ap_map_overlay/static/assets/fonts/.
- Upstream asset/route origin: ASSET_ATTRIBUTIONS.md. Public redistribution rights for game-derived visuals, maps, database content and third-party route coordinates are not established by attribution alone.

## Dependency obligations requiring exact-package review
- The runtime lockfile specifies exact Windows Python 3.12 wheel versions and hashes. It is not a license inventory and does not establish installed wheel contents or compliance.
- [Riverbank PyQt6 licensing](https://riverbankcomputing.com/software/pyqt): GPLv3 or commercial licensing. Free PyQt6 wheels are not LGPL bindings; Qt libraries have distinct licensing. See [Qt official LGPL/GPL guidance](https://www.qt.io/development/open-source-lgpl-obligations). Public distribution of a combined binary requires applicable GPL-compatible terms, corresponding source/build/installation information and notices, or verified alternate licensing. No commercial license evidenced; original MIT component notices remain intact.
- Python, PyInstaller, OpenCV and bundled components, NumPy, Pillow, pywin32, FastAPI, Uvicorn, Qt plugins and transitive dependencies require inspection of precise frozen contents and corresponding license terms/notices. Do not infer licenses from package names or lockfile. PyInstaller/pefile build tooling requires separate version and license review.
- Do not present the complete package as MIT-only or legally approved. Preserve corresponding source and installation information as applicable; do not impose incompatible restrictions.

## Status
Unresolved; no final package SBOM, complete wheel/embedded-library license bundle, source compliance determination or asset clearance has been produced. Public source and binary distribution must be reviewed separately. A local resource check or package digest cannot satisfy these obligations.
