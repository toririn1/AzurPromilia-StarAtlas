"""Bounded, local release provenance. Hashes establish identity, never licensing."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

MANIFEST_NAME = "BUILD_PROVENANCE.json"
MAX_FILES = 20000
MAX_FILE_BYTES = 1024 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024 * 1024
RIGHTS_REVIEW = "asset_and_dependency_rights_unverified"

def _canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",",":"),allow_nan=False).encode("utf8")

def hash_file(path):
    h=hashlib.sha256()
    count=0
    with path.open("rb") as src:
        for block in iter(lambda:src.read(1024*1024),b""):
            count+=len(block)
            if count>MAX_FILE_BYTES:raise ValueError("provenance file size exceeds bound")
            h.update(block)
    return count,h.hexdigest()

def digest_rows(rows):
    return hashlib.sha256(_canonical(rows)).hexdigest()

def _git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],stderr=subprocess.DEVNULL,timeout=15)

def source_snapshot(root):
    """Never include Git remotes, paths, usernames or status entries in report."""
    try:
        sha=_git(root,"rev-parse","--verify","HEAD^{commit}").decode("ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{40}",sha):raise ValueError
        dirty=bool(_git(root,"status","--porcelain=v1","--untracked-files=normal").strip())
        tracked={p.decode("utf8") for p in _git(root,"ls-files","-z").split(b"\0") if p}
        return sha,dirty,tracked
    except (OSError,subprocess.SubprocessError,UnicodeError,ValueError):
        return None,None,None

def git_inputs_match(root, commit, paths):
    """Compare actual worktree files through Git's path filters against HEAD blobs."""
    try:
        wanted=set(paths)
        expected={}
        for entry in _git(root,"ls-tree","-r","-z",commit).split(b"\0"):
            if not entry:continue
            info,path=entry.split(b"\t",1)
            mode,kind,oid=info.decode("ascii").split()
            path=path.decode("utf8")
            if path in wanted:
                if kind!="blob" or mode not in ("100644","100755"):return False
                expected[path]=oid
        if set(expected)!=wanted:return False
        ordered=sorted(wanted)
        if any("\n" in path or "\r" in path for path in ordered):return False
        result=subprocess.check_output(["git","-C",str(root),"hash-object","--stdin-paths"],
            input=("\n".join(ordered)+"\n").encode("utf8"),stderr=subprocess.DEVNULL,timeout=60)
        return result.decode("ascii").splitlines()==[expected[p] for p in ordered]
    except (OSError,subprocess.SubprocessError,UnicodeError,ValueError):
        return False


def classify_resource(path,boss_paths):
    if path in boss_paths:return "boss_portraits"
    if path.startswith("native_atlas/701001/"):return "home_visual_reference"
    if path.startswith("native_atlas/"):return "adventure_visual_references"
    if path.startswith("raw_apbm/assets/routes/"):return "upstream_builtin_routes"
    if path.startswith("raw_apbm/maps/poi/icons/"):return "poi_other_icons"
    if path.startswith("raw_apbm/maps/poi/"):return "poi_data"
    if path.startswith("raw_apbm/maps/cache/") or path.startswith("raw_apbm/maps/native/"):return "map_rasters"
    if "/assets/fonts/" in path:return "fonts_and_notices"
    if "/assets/kibo_pixels/" in path:return "kibo_atlas"
    if "/assets/collect_icons/" in path:return "collectible_atlas"
    if "/static/modules/" in path:return "web_modules"
    if "/static/localized_" in path:return "korean_display_tables"
    if path.startswith("raw_apbm/"):return "other_upstream_assets"
    if "/static/assets/" in path:return "other_static_art"
    return "web_static"

def _relative(path):
    value=Path(path).as_posix()
    p=PurePosixPath(value)
    if p.is_absolute() or not p.parts or ".." in p.parts or ":" in value or "\\" in value or any(ord(c)<32 for c in value):
        raise ValueError("invalid relative provenance path")
    return value

def _rows(root,paths,category,tracked=None):
    if len(paths)>MAX_FILES:raise ValueError("provenance file count exceeds bound")
    rows=[];seen=set();total=0
    for raw in sorted(_relative(p) for p in paths):
        if raw in seen:raise ValueError("duplicate provenance input")
        seen.add(raw)
        full=root/raw
        if not full.is_file():raise ValueError("missing provenance input")
        size,sha=hash_file(full)
        total+=size
        if total>MAX_TOTAL_BYTES:raise ValueError("provenance total size exceeds bound")
        row={"path":raw,"size":size,"sha256":sha,"category":category(raw)}
        if tracked is not None:row["git_tracked"]=raw in tracked
        rows.append(row)
    return rows

def _version(name):
    try:return metadata.version(name)
    except metadata.PackageNotFoundError:return None

def make_plan(root,files,documents,map_counts,app_version,qt_runtime):
    root=Path(root)
    commit,dirty,tracked=source_snapshot(root)
    boss_paths=set(map_counts["boss_portrait_resources"])
    rows=_rows(root,files,lambda p:classify_resource(p,boss_paths),tracked)
    if not boss_paths.issubset({r["path"] for r in rows}):raise ValueError("boss portraits absent from allowlist")
    docs=_rows(root,documents,lambda p:"release_document",tracked)
    deps=_rows(root,["requirements-windows-py312.lock.txt","requirements.txt"],lambda p:"dependency_specification",tracked)
    all_inputs=rows+docs+deps
    fingerprint=digest_rows(all_inputs)
    clean=commit is not None and dirty is False and tracked is not None
    tracked_complete=tracked is not None and all(r.get("git_tracked") is True for r in all_inputs)
    contents_match=clean and tracked_complete and git_inputs_match(root,commit,[r["path"] for r in all_inputs])
    return {"schema":"staratlas-release-provenance-v1",
            "stage":"resource_plan_only","generated_at_utc":datetime.now(timezone.utc).isoformat(),
            "upstream_app_version":app_version,
            "candidate_build_id":f"{app_version}-ko.g{commit[:12] if commit else 'unknown'}.{fingerprint[:12]}",
            "source_commit":commit,"source_tree_dirty":dirty,"source_git_clean":clean,
            "source_inputs_all_tracked":tracked_complete,"source_input_git_blobs_match":contents_match,
            "source_commit_binding_verified":clean and tracked_complete and contents_match,
            "source_binding_scope":"Observed clean Git status plus canonical blobs of explicit assets/docs/specs; not a reproducible binary proof.",
            "input_manifest_sha256":fingerprint,
            "resources":[r["path"] for r in rows],"resource_records":rows,"resource_count":len(rows),
            "resource_category_counts":dict(sorted(Counter(r["category"] for r in rows).items())),
            "map_counts":map_counts,"release_documents":[r["path"] for r in docs],"document_records":docs,"dependency_specs":deps,
            "build_environment":{"python":".".join(map(str,sys.version_info[:3])),**qt_runtime,
                                 "pyinstaller":_version("pyinstaller"),"pefile":_version("pefile")},
            "dependency_lock_note":"Lockfile identity only; installed wheel contents/licenses and reproducible build not certified.",
            "release_isolation_screen_passed":False,"package_validated":False,"exe_sha256":None,
            "package_tree_sha256":None,"archive_sha256":None,
            "distribution_review":RIGHTS_REVIEW,"public_distribution_approved":False}

def finalize_package(plan,dest,validation):
    """Called only after actual package validation. Manifest excludes itself."""
    dest=Path(dest)
    if not plan["source_commit_binding_verified"] or not validation.get("isolation_screen_passed"):
        raise ValueError("package provenance cannot bind unverified source or scan")
    paths=[]
    for p in dest.rglob("*"):
        if p.is_symlink() or p.is_junction():raise ValueError("linked package path")
        if p.is_file():
            rel=p.relative_to(dest).as_posix()
            if rel==MANIFEST_NAME:raise ValueError("unexpected preexisting provenance manifest")
            paths.append(rel)
            if len(paths)>MAX_FILES:raise ValueError("package file count bound")
    rows=_rows(dest,paths,lambda p:"package_file")
    if not any(r["path"]==validation.get("exe_name") and r["sha256"]==validation.get("exe_sha256") for r in rows):
        raise ValueError("package executable changed after validation")
    return {**plan,"stage":"local_package_validated","generated_at_utc":datetime.now(timezone.utc).isoformat(),
            "release_isolation_screen_passed":True,"package_validated":True,
            "exe_sha256":validation["exe_sha256"],"package_tree_sha256":digest_rows(rows),
            "package_files":rows,"package_tree_note":"Digest of sorted relative path, size and SHA256 rows; excludes this manifest.",
            "archive_sha256":None,"archive_note":"No archive produced. Final archive must be hashed externally, outside itself.",
            "validation":validation}
