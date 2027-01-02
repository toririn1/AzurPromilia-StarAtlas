# Portable launcher source (preview)

The launcher is new project code, supplied with its source for review under GPLv3-compatible project terms. Original upstream MIT notice and full GPLv3 text are in ../source/LICENSE and ../source/docs/GPL-3.0.txt. No third-party runtime binaries are included. Compile on Windows x64 with the Windows .NET Framework 4.x C# compiler, from this directory:

`csc.exe /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll /win32manifest:launcher.manifest /out:StarAtlas.exe PortableLauncher.cs`

Place executable beside _app. The embedded manifest hash is the exact portable source manifest; if modifying source, regenerate it and update the hash constant.

Runtime: Astral python-build-standalone CPython 3.12.16 Windows x64 install_only archive, release 20261211, https://github.com/astral-sh/python-build-standalone/releases/expanded_assets/20261211 . Exact asset name cpython-3.12.16+20261211-x86_64-pc-windows-msvc-install_only.tar.gz, published SHA256 f9dad5bbd14035202bf9598e2032ac15d3036b6ab3e1acaaa13d3f9986168b82. First-run download only with explicit consent; verify hash before extraction. Documentation: https://docs.astral.sh/python-build-standalone/ and https://docs.astral.sh/python-build-standalone/distributions/ ; the distribution's Python PSF and bundled component licenses remain with the upstream archive. Not a PSF-produced Windows binary installer. No actual archive download or independent artifact-signature verification was done in QA.

Dependencies: official PyPI wheels, 21 locked versions and exact SHA256s in ../source/requirements-windows-py312.lock.txt, dependency notices in ../source/DEPENDENCY-NOTICES.md. pip secure installation docs https://pip.pypa.io/en/latest/topics/secure-installs/ and https://pip.pypa.io/en/latest/topics/configuration/ . First-run app-local provisioning with --require-hashes, --only-binary, isolated config and no cache; cold network installation not tested. No commercial license asserted. Do not redistribute separately acquired runtime contents without satisfying applicable licenses.

Only the launcher EXE is included; no signing certificate or runtime is bundled. Full combined program rights review and full entrypoint validation remain pending.
