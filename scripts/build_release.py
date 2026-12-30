"""Check and build the Windows portable release using an explicit public asset manifest."""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ap_map_overlay.app_meta import APP_NAME, APP_VERSION
PACKAGE_NAME = "StarAtlas"
from ap_map_overlay.database import AREA_KEY_TO_ID, BOSS_PORTRAIT_ICONS, FILTER_GROUPS, MapDatabase
from ap_map_overlay.workshop_client import service_url
from scripts.release_provenance import MANIFEST_NAME, make_plan, finalize_package, RIGHTS_REVIEW
from scripts.release_license_bundle import BUNDLE_NAME, collect_runtime_notices
from scripts.staratlas_brand_icon import icon_bytes, write_icon

RAW = Path("raw_apbm")
ICONS = RAW / "maps/poi/icons"
STATIC = Path("ap_map_overlay/static")
KIBO_PIXELS = STATIC / "assets/kibo_pixels"
COLLECT_ICONS = STATIC / "assets/collect_icons"
STATIC_MODULES = STATIC / "modules"
README = "README_发布说明.txt"
RELEASE_DOCS = (README, "LICENSE", "README_EN.md", "README_KO.md", "README_LOCAL_KO.md",
                "README_CAPTURE_VISIBILITY.md", "README_WORKSHOP_ACCESS.md",
                "README_EASY_ROUTE_NEXT.md", "README_FAMILY_INDEX_NEXT.md",
                "README_FLIGHT_ROUTE_NEXT.md", "ASSET_ATTRIBUTIONS.md", "THIRD_PARTY_NOTICES.md")
POI_COUNT = 12239
PRIVATE_DIRS = {"ops_cloudflare", "state", "logs", "design_reference", ".venv", "__pycache__",
                "easy-route-family-local", "public-routes-vibe", "terrain-elevation-source",
                "catalog_imports", "private-route-catalog", "route-catalog-local", "profile-backups", "diagnostic-captures"}
PRIVATE_DATA_FILES = {"family-index-local.json", "family-candidates-local.json",
                      "height-raster-manifest.json", "guide-map-height-meta.json",
                      "name_crosswalk_ko.json", "family_index_preferences.json",
                      "guide-h-100.webp", "guide-h-101.webp", "guide-h-200.webp",
                      "login data", "local state", "cookies"}
# Public distribution still requires a rights review; the manifest is a local build allowlist.
DISTRIBUTION_REVIEW = RIGHTS_REVIEW
KOREAN_ASSETS = (
    "localized_names_ko.json", "localized_poi_names_ko.json", "localized_exhaustive_map_ko.json",
    "assets/ai_check.svg", "assets/ai_chevron_down.svg", "assets/ai_chevron_up.svg",
    "assets/fonts/PretendardVariable.ttf", "assets/fonts/PretendardVariable.woff2",
    "assets/fonts/Pretendard-OFL.txt", "assets/fonts/FONT_SOURCE.json",
    "assets/fonts/NanumSquareRoundB.ttf", "assets/fonts/NanumSquareRound-OFL.txt",
    "assets/fonts/NanumSquareRound-SOURCE.json",
)
PRIVATE_MARKERS = ("ops_cloudflare", "admin_key", "private_secret_")
PRIVATE_BYTES = tuple(s.encode(enc) for s in PRIVATE_MARKERS for enc in ("ascii", "utf-16-le", "utf-16-be"))


SUPPORTED_QT_MINOR_PREFIX = "6.12."
WIN10_SUPPORTED_OS_GUID = b"8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a"


def verify_qt6_runtime():
    from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

    if not str(QT_VERSION_STR).startswith(SUPPORTED_QT_MINOR_PREFIX):
        raise ValueError(
            f"构建环境 Qt 版本为 {QT_VERSION_STR}，未匹配已验证零 D3D9 探测的 {SUPPORTED_QT_MINOR_PREFIX}x 基线；"
            "升级 Qt 次版本前须先实跑 tests/test_diagnostics.py 的真 Windows 平台 IAT 计数测试。"
        )
    return {"qt_version": str(QT_VERSION_STR), "pyqt_version": str(PYQT_VERSION_STR)}


def kibo_pixel_files():
    folder = ROOT / KIBO_PIXELS
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("发布资源缺少奇波像素图鉴 manifest.json")
    files = {KIBO_PIXELS / p.name for p in folder.glob("*.png") if p.is_file()}
    catalog = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in catalog.values():
        if entry.get("is_pixel") and KIBO_PIXELS / entry["file"] not in files:
            raise ValueError(f"奇波图鉴引用了缺失的像素图：{entry['file']}")
    return files | {KIBO_PIXELS / "manifest.json"}


def collect_icon_files():
    folder = ROOT / COLLECT_ICONS
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("发布资源缺少采集物图鉴 manifest.json")
    files = {COLLECT_ICONS / p.name for p in folder.glob("*.png") if p.is_file()}
    catalog = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in catalog.values():
        if entry.get("file") and COLLECT_ICONS / entry["file"] not in files:
            raise ValueError(f"采集物图鉴引用了缺失的图标：{entry['file']}")
    return files | {COLLECT_ICONS / "manifest.json"}


def static_module_files():
    folder = ROOT / STATIC_MODULES
    if not folder.is_dir():
        return set()
    return {
        STATIC_MODULES / p.name
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in {".js", ".css"}
    }


def manifest(*, with_metadata=False):
    files = {STATIC / name for name in ("app.js", "style.css", "index.html", "assets/sifria_bg.jpg",
                                        "assets/lumi_icon.png", "assets/lumi_icon.ico", "assets/special_kibo_compass.png",
                                        "assets/rare_kibo_egg_template.png")}
    files.update(STATIC / name for name in KOREAN_ASSETS)
    files.update(kibo_pixel_files())
    files.update(collect_icon_files())
    files.update(static_module_files())
    files.update(RAW / "assets" / name for name in ("app.ico", "app.png", "game_boundary.json", "special_kibo_minimap.png"))
    files.add(RAW / "maps/poi/region-exploration-data.js")
    files.add(RAW / "maps/native/tex_minimap_200000.webp")
    # Keep the visual reference for the player home in addition to the three POI regions.
    for name in ("map.json", "reference.jpg"):
        files.add(Path("native_atlas/701001") / name)
    for key, aid in AREA_KEY_TO_ID.items():
        for name in ("map.json", "reference.jpg"):
            files.add(Path("native_atlas") / str(aid) / name)
        files.add(RAW / f"maps/poi/tc-{aid}.js")
        for scale in ("d2", "d8"):
            files.add(RAW / f"maps/cache/{key}_z7_{scale}.png")
    for route in ("fls-1-full", "fls-2-mini", "fls-3-boss", "xysg-1-full", "xysg-2-mini", "xysg-3-boss", "xysg-4-butterfly-bat"):
        files.add(RAW / f"assets/routes/gzhzr-{route}.apbroute.json")

    with tempfile.TemporaryDirectory(prefix="atlas-release-") as temp:
        db = MapDatabase(state_file=Path(temp) / "user_progress.json")
        rows = [poi for region in db.pois_by_area.values() for poi in region]
        portraits = {p.icon_rel for p in rows if p.category == "boss"}
        if (len(rows), len(portraits), sum(map(len, db.routes_by_area.values()))) != (POI_COUNT, 27, 7):
            raise ValueError("点位、首领立绘或路线数量不符")
        icons = {p.icon_rel for p in rows} | {g["icon"] for g in FILTER_GROUPS} | set(BOSS_PORTRAIT_ICONS.values())
        icons.update(("game/mapnode_boss_sjbg.png", "game/mapnode_godboss_02.png", "game/mapnode_boss_02.png",
                      "kibo-puzzle.png", "check.png"))
        # Include the companion atlas' static icon vocabulary as well as dynamically resolved POI icons.
        for icon in (ROOT / ICONS).rglob("*"):
            if icon.suffix.lower() in {".png", ".svg"}:
                icons.add(icon.relative_to(ROOT / ICONS).as_posix())
        files.update(ICONS / icon for icon in icons)
    # Development worktrees share the read-only raw asset tree via a junction.
    raw_root = (ROOT / RAW).resolve()
    for path in [*files, *(Path(name) for name in RELEASE_DOCS), Path("run_overlay.py")]:
        check_public_name(path)
        source = ROOT / path
        allowed_root = raw_root if path.is_relative_to(RAW) else ROOT
        if not source.resolve().is_relative_to(allowed_root) or not source.is_file() or source.stat().st_size == 0:
            raise ValueError(f"发布资源缺失或无效：{path}")
    paths = sorted(files)
    counts = {"adventure_area_ids": sorted(AREA_KEY_TO_ID.values()), "visual_reference_area_ids": sorted(set(AREA_KEY_TO_ID.values()) | {701001}), "adventure_poi_count": len(rows), "builtin_route_count": sum(map(len, db.routes_by_area.values())), "boss_portrait_count": len(portraits), "boss_portrait_resources": sorted((ICONS / icon).as_posix() for icon in portraits)}
    return (paths, counts) if with_metadata else paths


def check_public_name(name):
    name = str(name).casefold().replace("\\", "/")
    parts = name.split("/")
    if (PRIVATE_DIRS.intersection(parts) or PRIVATE_DATA_FILES.intersection(parts)
            or any(part.startswith(("vibe-curated-", "public-routes-", ".env.")) or part == ".env" or part.endswith((".key", ".pfx", ".p12", ".backup", ".bak")) for part in parts)
            or any(marker in name for marker in PRIVATE_MARKERS)):
        raise ValueError("发布目录或归档含有私密路径（已隐藏文件名）")


def check_public_bytes(data):
    data = data.lower()
    if any(marker in data for marker in PRIVATE_BYTES):
        raise ValueError("发布内容含有私密标记（已隐藏内容）")


def verify_isolation(dest, *, require_embedded_scan=False):
    if dest.is_symlink() or dest.is_junction() or not dest.is_dir():
        raise ValueError("发布路径无效")
    for path in dest.rglob("*"):
        check_public_name(path.relative_to(dest))
        if path.is_symlink() or path.is_junction():
            raise ValueError("发布目录含有外部链接")
        if path.is_file():
            check_public_bytes(path.read_bytes())
            if path.suffix.lower() == ".zip":
                with zipfile.ZipFile(path) as archive:
                    for entry in archive.infolist():
                        check_public_name(entry.filename)
                        check_public_bytes(archive.read(entry))
    # PyInstaller compresses both the entry script and the collected Python modules.
    exe_path = dest / (PACKAGE_NAME + ".exe")
    if exe_path.is_file():
        try:
            from PyInstaller.archive.readers import CArchiveReader
        except ImportError:
            if require_embedded_scan:
                raise ValueError("PyInstaller embedded scan unavailable") from None
            return
        archive = CArchiveReader(str(exe_path))
        for name in archive.toc:
            check_public_name(name)
            if name.lower().endswith(".pyz"):
                modules = archive.open_embedded_archive(name)
                for module in modules.toc:
                    check_public_name(module)
                    check_public_bytes(modules.extract(module, raw=True) or b"")
            else:
                check_public_bytes(archive.extract(name))


def validate_release(dest, files):
    import pefile

    exe = dest / (PACKAGE_NAME + ".exe")
    verify_isolation(dest, require_embedded_scan=True)
    entries = list(dest.rglob("*"))
    # Validate against the full deterministic allowlist, not a stale asset count.
    if len(files) != len(set(files)) or set(files) != set(manifest()):
        raise ValueError("发布资源与明确允许的资源清单不一致")
    for rel in files:
        if (ROOT / rel).read_bytes() != (dest / "_internal" / rel).read_bytes():
            raise ValueError(f"离线资源校验失败：{rel}")
    for name in RELEASE_DOCS:
        if (ROOT / name).read_bytes() != (dest / name).read_bytes():
            raise ValueError("发布说明或许可证与源码不一致")

    # Only the original geometric mark is embedded; old runtime assets stay external.
    ico = icon_bytes()
    expected = {}
    for n in range(struct.unpack_from("<H", ico, 4)[0]):
        w, h, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", ico, 6 + n*16)
        expected[w or 256, h or 256] = ico[offset:offset+size]
    manifest_admin_ok = False
    manifest_win10_guid_ok = False
    with pefile.PE(str(exe), fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        resources = {entry.id: entry.directory.entries for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries}
        def payload(entry):
            data = entry.directory.entries[0].data.struct
            return pe.get_data(data.OffsetToData, data.Size)
        if set(resources)!={3,14,24} or any(len(entry.directory.entries)!=1 for entries in resources.values() for entry in entries):
            raise ValueError("Unexpected PE resource type or language")
        images = {entry.id: payload(entry) for entry in resources[3]}
        group, = resources[14]
        group = payload(group)
        if 24 in resources:
            manifests = [payload(entry) for entry in resources[24]]
            manifest_admin_ok = any(b"requireAdministrator" in m for m in manifests)
            manifest_win10_guid_ok = any(WIN10_SUPPORTED_OS_GUID in m.lower() for m in manifests)
        actual = {};used=set()
        for n in range(struct.unpack_from("<H", group, 4)[0]):
            w, h, _, _, _, _, _, image_id = struct.unpack_from("<BBBBHHIH", group, 6+n*14)
            if image_id in used:raise ValueError("Duplicate icon resource")
            used.add(image_id);actual[w or 256, h or 256] = images[image_id]
        if used!=set(images):raise ValueError("Unexpected extra icon resource")
    from PyInstaller.archive.readers import CArchiveReader
    embedded=CArchiveReader(str(exe))
    if any(v[-1] not in ("s","m","M","z") for v in embedded.toc.values()):
        raise ValueError("Unexpected embedded binary/data payload")
    if not manifest_admin_ok:
        raise ValueError("可执行文件缺少 requireAdministrator 管理员清单，将导致管理员游戏内 F6 / F8 热键被 UIPI 拦截")
    if not manifest_win10_guid_ok:
        raise ValueError("可执行文件缺少 Win10/11 supportedOS 清单 GUID，将触发系统旧版兼容层降级")
    internal_names = [p.name.lower() for p in (dest / "_internal").rglob("*") if p.is_file()]
    if any("pyqt5" in n or "qt5core" in n or "qt5widgets" in n for n in internal_names):
        raise ValueError("发布目录混入了旧版 PyQt5 / Qt5 运行库文件")
    if "qwindows.dll" not in internal_names:
        raise ValueError("发布目录缺少 Qt6 Windows 平台插件 qwindows.dll")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    if actual != expected or set(actual) != {(n, n) for n in sizes}:
        raise ValueError("可执行文件的露米图标与七档源图不符")
    return dict(file_count=sum(p.is_file() for p in entries),
                bytes=sum(p.stat().st_size for p in entries if p.is_file()),
                assets_verified=len(files), embedded_original_icon_sizes=sizes, embedded_code_only_screen=True, isolation_screen_passed=True,
                isolation_screen_scope="path/link and configured private marker scan, not a comprehensive secret or license audit",
                exe_name=exe.name,
                exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest())


def trim_unused_video_plugin(stage):
    """Remove only OpenCV's optional movie-file plugin; image recognition remains intact."""
    import pefile
    # Abort if a future app module references the video file backend.
    inputs = [ROOT / "run_overlay.py", *(ROOT / "ap_map_overlay").rglob("*.py")]
    terms = ("VideoCapture", "VideoWriter", "CAP_FFMPEG")
    if any(any(term in file.read_text(encoding="utf-8") for term in terms) for file in inputs):
        raise ValueError("video backend is used; do not trim")
    cv2_root = stage / "_internal" / "cv2"
    with pefile.PE(str(cv2_root / "cv2.pyd"), fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        if any(b"ffmpeg" in entry.dll.lower() for entry in pe.DIRECTORY_ENTRY_IMPORT):
            raise ValueError("FFmpeg is a static dependency; do not trim")
    removed = 0
    for plugin in cv2_root.glob("opencv_videoio_ffmpeg*_64.dll"):
        if plugin.is_symlink() or plugin.is_junction() or not plugin.resolve().is_relative_to(stage.resolve()):
            raise ValueError("invalid optional plugin path")
        removed += plugin.stat().st_size
        plugin.unlink()
    return removed

def workshop_hook(work):
    """Inject deployment settings only into this build's temporary hook."""
    url = service_url(os.environ.get("AP_WORKSHOP_API_URL"))
    if not url:
        return []
    hook = work / "workshop_runtime.py"
    hook.write_text(f"from ap_map_overlay import workshop_client\nworkshop_client.WORKSHOP_API_URL = {url!r}\n",
                    encoding="utf-8")
    return ["--runtime-hook", str(hook)]


def reuse_base_library(stage, base):
    """Reuse installed stdlib archive only when every member is byte-identical.
    PyInstaller ZIP metadata is nondeterministic across identical builds.
    This avoids redistributing unchanged runtime archive bytes in code deltas.
    """
    base=Path(base).resolve();old=base/"_internal"/"base_library.zip";new=stage/"_internal"/"base_library.zip"
    m=json.loads((base/MANIFEST_NAME).read_text(encoding="utf8"))
    if not(m.get("package_validated") is True and m.get("source_commit_binding_verified") is True):raise ValueError("unverified runtime base")
    row=next(r for r in m["package_files"] if r["path"]=="_internal/base_library.zip")
    if old.is_symlink() or old.is_junction() or old.stat().st_size!=row["size"] or hashlib.sha256(old.read_bytes()).hexdigest()!=row["sha256"]:raise ValueError("runtime base changed")
    with zipfile.ZipFile(old) as a,zipfile.ZipFile(new) as b:
        aa=a.namelist();bb=b.namelist()
        if len(aa)!=len(set(aa)) or len(bb)!=len(set(bb)) or set(aa)!=set(bb) or any(a.read(n)!=b.read(n) for n in aa):raise ValueError("runtime archive contents changed; code-only delta not possible")
    shutil.copyfile(old,new)
    if hashlib.sha256(new.read_bytes()).hexdigest()!=row["sha256"]:raise ValueError("runtime archive reuse verification failed")


def main():
    parser = argparse.ArgumentParser(description=f"构建 {APP_NAME} {APP_VERSION}")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--replace", action="store_true", help="校验新包后替换旧的纯发布目录")
    parser.add_argument("--release-tag", help="Version identity for an update-ready local package")
    parser.add_argument("--trim-unused-video", action="store_true", help="Remove only unused dynamic movie backend after dependency check")
    parser.add_argument("--reuse-base-runtime", type=Path, help="Reuse exact equivalent standard library ZIP from verified local base for a code-only delta")
    args = parser.parse_args()
    if args.release_tag:
        from ap_map_overlay.release_channel import _key
        _key(args.release_tag)
    qt_runtime = verify_qt6_runtime()
    # A code-only delta carries the small compiled launcher inside the app EXE.
    # Refuse stale generated bytes whenever either launcher source changes.
    from ap_map_overlay import launcher_payload
    import base64, zlib
    for name, expected in (("StarAtlasLauncher.cs",launcher_payload.SOURCE_SHA256),("StarAtlasAssetBootstrap.cs",launcher_payload.ASSET_BOOTSTRAP_SHA256)):
        if hashlib.sha256((ROOT/"scripts"/name).read_bytes()).hexdigest()!=expected:
            raise ValueError("Embedded root launcher must be regenerated: "+name)
    embedded=zlib.decompress(base64.b64decode(launcher_payload.LAUNCHER_ZLIB_BASE64,validate=True))
    if hashlib.sha256(embedded).hexdigest()!=launcher_payload.LAUNCHER_SHA256:
        raise ValueError("Embedded root launcher payload mismatch")
    files, counts = manifest(with_metadata=True)
    dest = ROOT / "dist" / PACKAGE_NAME
    plan = make_plan(ROOT, files, RELEASE_DOCS, counts, APP_VERSION, qt_runtime)
    if args.release_tag:plan["release_tag"]=args.release_tag
    # --check is source/input verification only. A preexisting dist may be stale;
    # never count its presence as verification of this source candidate.
    print(json.dumps(plan, ensure_ascii=False))
    if args.check:
        return
    if not plan["source_commit_binding_verified"]:
        raise SystemExit("Local build requires a clean Git revision and all allowlisted inputs tracked; review plan for mismatches.")
    if dest.exists() and not args.replace:
        raise SystemExit(f"输出目录已存在，使用 --replace 可重新编译：{dest}")
    dest.parent.mkdir(exist_ok=True)
    if dest.exists():
        # Permit replacing the original upstream layout or the complete new layout,
        # never a mixed/partial folder containing user files.
        root_files = {p.name for p in dest.iterdir()}
        base_files = {PACKAGE_NAME+".exe", "_internal"}
        root_files.discard(BUNDLE_NAME)  # optional new release notice folder
        if dest.resolve() != dest or root_files not in (base_files | {README}, base_files | (set(RELEASE_DOCS)-{"THIRD_PARTY_NOTICES.md"}), base_files | set(RELEASE_DOCS), base_files | set(RELEASE_DOCS) | {MANIFEST_NAME}):
            raise SystemExit("目标目录包含非发布内容，已保留原目录")
        if any(p.is_symlink() or p.is_junction() or p.name.casefold() in PRIVATE_DIRS
               for p in dest.rglob("*")):
            raise SystemExit("目标目录包含运行数据或链接，已保留原目录")
    work = dest.parent / f".atlas-build-{uuid.uuid4().hex[:8]}"
    work.mkdir(parents=True, exist_ok=False)
    try:
        stage = work / "release" / PACKAGE_NAME
        brand_icon=write_icon(work/"staratlas-original.ico")
        cmd = [sys.executable, "-m", "PyInstaller", "--onedir", "--windowed", "--noupx", "--uac-admin", "--name", PACKAGE_NAME,
               "--workpath", str(work / "work"), "--specpath", str(work),
               "--distpath", str(stage.parent), "--icon", str(brand_icon),
               "--collect-submodules", "uvicorn", "--exclude-module", "PyQt5",
               "--exclude-module", "tests", "--exclude-module", "ops_cloudflare"]
        cmd += ["--runtime-hook", str(ROOT/"scripts/runtime_memory_defaults.py")]
        cmd += workshop_hook(work)
        # Stage explicit manifest assets under work/datas so PyInstaller receives a few
        # directory --add-data arguments instead of exceeding Windows' 32 KB command-line limit.
        staged_datas = work / "datas"
        for rel in files:
            dst = staged_datas / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dst)
        for top in sorted({rel.parts[0] for rel in files}):
            cmd += ["--add-data", f"{staged_datas / top};{top}"]
        subprocess.run([*cmd, str(ROOT / "run_overlay.py")], cwd=ROOT, check=True,
                       env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(work / "cache")})
        for name in RELEASE_DOCS:
            shutil.copy2(ROOT / name, stage / name)
        removed_video_bytes = trim_unused_video_plugin(stage) if args.trim_unused_video else 0
        if args.reuse_base_runtime is not None:reuse_base_library(stage,args.reuse_base_runtime)
        notice_summary = collect_runtime_notices(ROOT, stage)
        result = validate_release(stage, files)
        result.update(notice_summary)
        result["removed_unused_video_bytes"] = removed_video_bytes
        after = make_plan(ROOT, files, RELEASE_DOCS, counts, APP_VERSION, qt_runtime)
        if not after["source_commit_binding_verified"] or after["source_commit"] != plan["source_commit"] or after["input_manifest_sha256"] != plan["input_manifest_sha256"]:
            raise ValueError("Source or allowlisted inputs changed during build")
        evidence = finalize_package(plan, stage, result)
        (stage / MANIFEST_NAME).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        # Keep the previous directory intact until compilation and verification succeed.
        previous = dest.parent / (work.name + "-previous")
        if dest.exists():
            dest.rename(previous)
        try:
            stage.rename(dest)
        except OSError:
            if previous.exists():
                previous.rename(dest)
            raise
        if previous.exists():
            shutil.rmtree(previous)
        print(json.dumps(evidence, ensure_ascii=False))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"发布目录：{dest}")


if __name__ == "__main__":
    main()
