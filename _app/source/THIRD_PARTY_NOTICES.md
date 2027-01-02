# Third-party notices review — incomplete; not a redistribution clearance

This candidate preserves the original StarAtlas MIT notice in LICENSE and attribution in ASSET_ATTRIBUTIONS.md. The app is an unofficial Korean fork, not a publisher-authorized release.

## Software distribution terms (2027-01-01)
The original StarAtlas MIT copyright and permission notice remains unchanged in LICENSE. The combined program using GPL PyQt6 is to be conveyed under GNU GPL version 3 and applicable separate component terms; no extra restriction on copying, modifying or redistribution (including for a fee) is imposed. This project provides its own releases free of charge. This is not a grant of rights to game assets or third-party data. Modified files and dates are documented in the source change record. The full GPLv3 text is included in the source at docs/GPL-3.0.txt and in the runtime notice bundle under PyQt6. This candidate is not cleared for public conveyance: the exact corresponding source and required build/installation information must be available to recipients first.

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


## Exact-version notice inventory (local build)

The build now copies the actual installed, lock-matched dependency license files to `THIRD_PARTY_LICENSES/` and creates an integrity inventory. Its manifest is included in the package tree digest. A source mismatch or missing notice stops the build. This does not establish rights for game maps, images, or community routes.

### Corresponding-source preparation

- The exact StarAtlas source commit is recorded in `BUILD_PROVENANCE.json`. The [project repository](https://github.com/toririn1/AzurPromilia-StarAtlas) is not evidence that this exact commit or complete corresponding source is publicly available; the upstream MIT notice must remain with the fork. The repository contains build scripts, the pinned runtime dependency list, and portable-launcher source.
- [PyQt6 6.12.0 source distribution](https://pypi.org/project/PyQt6/6.12.0/#files) is explicitly available under GPL-3.0-only; the Windows x64 wheel SHA-256 matches the locked artifact.
- [Qt 6.12.1 corresponding upstream source archives](https://download.qt.io/official_releases/qt/6.12/6.12.1/single/) are available; the actual bundled Qt configuration, relevant component notices, patches, and replacement/relinking instructions still require exact verification.
- [PyQt6-sip 13.13.2 source distribution](https://pypi.org/project/PyQt6-sip/13.13.2/#files) is available under BSD-2-Clause.
- Rebuild instructions are in `docs/UPDATE_PORTABLE_KO.md` and `scripts/build_release.py`; use the exact commit and runtime wheel hashes. For a combined public binary, retain the applicable GPL/LGPL source and installation obligations and provide equivalent access to the complete corresponding source as required; these links are an initial source inventory, not a completed source offer.

The notice inventory does not change `public_distribution_approved=false`. Do not mark the package cleared solely because the source and notice hashes match.
