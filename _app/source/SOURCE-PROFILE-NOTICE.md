# StarAtlas source portable distribution

Original StarAtlas copyright and MIT permission notice are retained in LICENSE.
The combined application using free PyQt6 is distributed under GNU GPL version 3
and applicable component terms. The full GPLv3 text is in docs/GPL-3.0.txt.
See THIRD_PARTY_NOTICES.md, DEPENDENCY-NOTICES.md and ASSET_ATTRIBUTIONS.md.
This is an unofficial fan project. These notices do not establish rights to
third-party game data or artwork and do not imply publisher endorsement.

## First run

StarAtlas.exe is the included asInvoker launcher. Keep it beside _app.
With explicit consent it downloads the pinned Python runtime and hash-locked
dependencies into this folder. It then asks you to select a separately obtained
compatible original folder or explicitly download the pinned upstream archive.
Only verified resources are imported. The original program is not executed.
Game assets, routes, fonts and personal records are not bundled here.
You must have the right to obtain and use any selected or downloaded material.

Stable is the default update track. Unstable requires an explicit opt-in.
Manual checks work with automatic checks disabled. Installing a signed update
and restarting require explicit consent. Older unrelated installations are not
automatically migrated. Keep the entire portable folder together.

## Source and build

The application source is in _app/source. Launcher source, manifest and build
instructions are in _app/launcher-source. See its BUILD.md for compilation and
normalization. The pinned runtime dependency list is
requirements-windows-py312.lock.txt. The runtime is acquired separately on first
run; retain the applicable notices for any separately distributed dependencies.
The source manifest and embedded launcher pin must be regenerated after changes.
Corresponding source and installation information must accompany any
conveyance as required by the applicable licenses. Review all rights before
public distribution.
