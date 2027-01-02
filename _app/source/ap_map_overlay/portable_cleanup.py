"""Retire only verified, older managed package files; never delete user state/logs.

Runs once after a successful updated startup. The current and immediately
previous versions are never candidates. Unknown content, links, permissions
failures, or a changed pointer cause a skip rather than a forced cleanup.
"""
from __future__ import annotations
from contextlib import contextmanager
import ctypes,logging,os,re,time,secrets,shutil
from pathlib import Path
from . import portable_activation as a,portable_delta as d,portable_update as u,release_channel as c

log=logging.getLogger(__name__)
RETIRE=".staratlas-retire.json"

@contextmanager
def background_io():
    """Only lower this updater thread's CPU/I/O priority, not any game process."""
    enabled=False
    if os.name=="nt":
        try:
            k=ctypes.windll.kernel32
            k.GetCurrentThread.restype=ctypes.c_void_p
            k.SetThreadPriority.argtypes=[ctypes.c_void_p,ctypes.c_int]
            k.SetThreadPriority.restype=ctypes.c_int
            thread=k.GetCurrentThread()
            enabled=bool(k.SetThreadPriority(thread,0x10000))
        except (OSError,AttributeError):pass
    try:yield
    finally:
        if enabled:
            try:k.SetThreadPriority(thread,0x20000)
            except (OSError,AttributeError):pass


def _present(path):
    try:path.lstat();return True
    except FileNotFoundError:return False


def _archive_logs(root,version):
    path=version/"logs"
    if not _present(path):return
    d._safe(path,directory=True)
    archive=root/"state"/"archived-update-logs"
    archive.mkdir(exist_ok=True);d._chain(archive)
    target=archive/(version.name+"-"+secrets.token_hex(4))
    # Rename a real directory on the same install volume; no reading/deleting logs.
    if _present(target):raise u.UpdateError("log archive collision")
    path.rename(target)


def _remaining(version,records,marker):
    actual={};directories=[]
    expected=set(records)|{d.BUILD,d.DELTA,RETIRE}
    def error(e):raise e
    for home,dirs,files in os.walk(version,followlinks=False,onerror=error):
        home=Path(home)
        for name in tuple(dirs):
            folder=d._safe(home/name,directory=True)
            if home==version and name=="logs":dirs.remove(name);continue
            rel=folder.relative_to(version).as_posix()
            if not any(k.startswith(rel+"/") for k in records):raise u.UpdateError("unexpected package directory")
            directories.append(folder)
        for name in files:
            path=d._safe(home/name);rel=d._rel(path.relative_to(version).as_posix())
            if rel not in expected or rel in actual:raise u.UpdateError("unexpected package file")
            actual[rel]=path
    if d.BUILD not in actual:raise u.UpdateError("missing package metadata")
    if not marker and not set(records)<=set(actual):raise u.UpdateError("incomplete unmarked package")
    if marker and actual.get(RETIRE) is None:raise u.UpdateError("missing retire marker")
    for rel,path in actual.items():
        if rel in records and u._digest(path,u.MAX_FILE)!=records[rel]:raise u.UpdateError("modified package file")
    return actual,directories


def _retire(root,version,pointer):
    d._chain(version)
    if not _present(version/d.BUILD) and set(x.name for x in version.iterdir())=={RETIRE}:
        marker=d._read(version/RETIRE)
        if marker.get("schema")!="staratlas-retire-v1" or marker.get("tag")!=version.name or not d._hex(marker.get("tree")):raise u.UpdateError("invalid remaining marker")
        if a.read_pointer(root)!=pointer:raise u.UpdateError("pointer changed")
        (version/RETIRE).unlink();version.rmdir();return 0
    meta=d._read(version/d.BUILD)
    records=d.provenance(meta,tag=version.name)
    if any(k!="StarAtlas.exe" and k not in d.DOCS and not k.startswith(("_internal/","THIRD_PARTY_LICENSES/")) for k in records):raise u.UpdateError("nonmanaged package file")
    if _present(version/d.DELTA):
        delta=d._read(version/d.DELTA)
        if delta.get("schema")!=d.SCHEMA or delta.get("target_tag")!=version.name or delta.get("target_tree")!=meta["package_tree_sha256"] or delta.get("target_commit")!=meta["source_commit"] or delta.get("target_manifest_sha256")!=d.digest(meta):raise u.UpdateError("unverified delta metadata")
    marker=version/RETIRE
    identity={"schema":"staratlas-retire-v1","tag":version.name,"tree":meta["package_tree_sha256"]}
    resume=_present(marker)
    if resume and d._read(marker)!=identity:raise u.UpdateError("invalid retire marker")
    actual,dirs=_remaining(version,records,resume)
    if a.read_pointer(root)!=pointer:raise u.UpdateError("pointer changed")
    # Keep diagnostic data intact, even when package deletion later fails.
    try:_archive_logs(root,version)
    except (OSError,ValueError):
        # A protected diagnostic directory may not be movable. Its contents
        # remain untouched; known immutable files need not remain beside it.
        log.info("Old diagnostic folder preserved in place: %s",version.name)
    if not resume:
        with marker.open("xb") as f:f.write(d.canonical(identity));f.flush();os.fsync(f.fileno())
    removed=0
    for rel,path in actual.items():
        if rel not in records:continue
        if a.read_pointer(root)!=pointer:raise u.UpdateError("pointer changed")
        d._chain(path.parent);d._safe(path)
        if path.stat().st_size!=records[rel][0]:raise u.UpdateError("package changed")
        path.unlink();removed+=records[rel][0]
    for folder in sorted(dirs,key=lambda p:len(p.parts),reverse=True):
        d._safe(folder,directory=True);folder.rmdir()
    # Metadata is deleted last. An unexpected file stops cleanup without deletion.
    if set(x.name for x in version.iterdir())-{d.BUILD,d.DELTA,RETIRE,"logs"}:raise u.UpdateError("unknown remaining data")
    if a.read_pointer(root)!=pointer:raise u.UpdateError("pointer changed")
    for name in (d.DELTA,d.BUILD,RETIRE):
        path=version/name
        if _present(path):d._safe(path);path.unlink()
    if not _present(version/"logs"):version.rmdir()
    return removed


def prune_old_versions(root,*,require_lineage=True):
    root=d._chain(a._root(root));pointer=a.read_pointer(root)
    if pointer.previous is None:return {"removed":[],"skipped":[],"bytes":0}
    cutoff=c._key(pointer.previous.tag);versions=d._chain(root/"staratlas-versions")
    result={"removed":[],"skipped":[],"bytes":0}
    with background_io():
        checked=False
        for version in versions.iterdir():
            if version.name in (pointer.current.tag,pointer.previous.tag):continue
            try:
                key=c._key(version.name)
                # Retain stable fallback packages while running preview. Never
                # assume an older stable binary understands newer preview state.
                if c.tag_channel(pointer.current.tag)=="preview" and c.tag_channel(version.name)=="stable":continue
            except ValueError:continue
            if key>=cutoff:continue  # future staging is never touched
            try:
                if not _present(version/d.BUILD) and set(x.name for x in version.iterdir())=={"logs"}:continue
                if not checked:
                    a.executable(root,pointer.current);a.executable(root,pointer.previous);checked=True
                if require_lineage:
                    from . import build_lineage as identity
                    if identity.require_official(root)[0]!=pointer or identity.package_lineage(version,verify=True)[0]!=identity.OFFICIAL:
                        raise u.UpdateError("unknown or foreign lineage")
                result["bytes"]+=_retire(root,version,pointer)
                result["removed"].append(version.name)
            except (OSError,ValueError) as e:
                result["skipped"].append(version.name)
                log.info("Old managed package kept: %s (%s)",version.name,type(e).__name__)
    return result


_STAGE_NAME=re.compile(r"\.(?:delta-)?stage-[a-z0-9_]{8}")


def mark_stage(root,stage):
    root=d._chain(a._root(root));stage=d._chain(stage)
    if stage.parent!=root/"staratlas-versions" or not _STAGE_NAME.fullmatch(stage.name):raise u.UpdateError("invalid owned stage")
    cache=root/".staratlas-update-cache";cache.mkdir(exist_ok=True);d._chain(cache)
    marker=cache/("stage-owner-"+stage.name.lstrip(".")+".json")
    with marker.open("xb") as f:f.write(d.canonical({"schema":"staratlas-stage-owner-v1","stage":stage.name}));f.flush();os.fsync(f.fileno())
    return marker


def clear_stage_marker(marker,stage):
    if marker is None:return
    try:
        # Retain marker if extraction cleanup failed; startup can resume later.
        if stage is None or not _present(stage):d._safe(marker);marker.unlink()
    except (OSError,ValueError):pass


def _remove_stale_stage(root,marker):
    data=d._read(marker);name=data.get("stage")
    if data.get("schema")!="staratlas-stage-owner-v1" or not isinstance(name,str) or not _STAGE_NAME.fullmatch(name) or marker.name!="stage-owner-"+name.lstrip(".")+".json":raise u.UpdateError("unverified temporary directory")
    stage=root/"staratlas-versions"/name
    if _present(stage):
        d._chain(stage)
        def error(e):raise e
        for parent,dirs,files in os.walk(stage,followlinks=False,onerror=error):
            for item in dirs:d._safe(Path(parent)/item,directory=True)
            for item in files:d._safe(Path(parent)/item)
        # Marker binds an app-created private extraction folder, not a user path.
        shutil.rmtree(stage)
    marker.unlink()


def clean_stale_downloads(root,*,now=time.time):
    """Only aged regular updater cache files, never arbitrary ZIPs or state."""
    root=d._chain(a._root(root));cache=root/".staratlas-update-cache";count=0
    # Only exact known disposable preference/cache staging names; never
    # sweep unknown .tmp files or progress recovery backups.
    state=d._chain(root/"state")
    for path in state.iterdir():
        if not re.fullmatch(r"\.(?:update-ui|workshop-cache|preview-mode|update-channel|nearby-mode|nearby-vector)-[a-z0-9_]{8}",path.name):continue
        try:
            d._safe(path)
            if now()-path.stat().st_mtime>=86400:path.unlink();count+=1
        except (OSError,ValueError):continue
    # Interrupted, tightly scoped app-owned diagnostic and launcher atomic writes.
    for folder,pattern in ((root,r"\.staratlas-launcher-[a-z0-9_]{8}\.tmp"),(state/"logs",r"\.support-event-[a-z0-9_]{8}")):
        if not _present(folder):continue
        try:d._chain(folder)
        except (OSError,ValueError):continue
        for path in folder.iterdir():
            if not re.fullmatch(pattern,path.name):continue
            try:
                d._safe(path)
                if now()-path.stat().st_mtime>=86400:path.unlink();count+=1
            except (OSError,ValueError):continue
    if not _present(cache):return count
    d._chain(cache)
    for path in cache.iterdir():
        download=bool(re.fullmatch(r"(?:download-[a-z0-9_]{8}\.zip|ready-[0-9a-f]{32})",path.name))
        stage=bool(re.fullmatch(r"stage-owner-(?:delta-)?stage-[a-z0-9_]{8}\.json",path.name))
        if not (download or stage):continue
        try:
            d._safe(path)
            if now()-path.stat().st_mtime<86400:continue
            if stage:_remove_stale_stage(root,path)
            else:path.unlink()
            count+=1
        except (OSError,ValueError):continue
    return count


def clean_after_startup(root=None):
    from .portable_update_controller import installed_root
    from . import build_lineage as identity
    root=installed_root() if root is None else root
    if root is None:return
    try:identity.require_official(root,verify=True)
    except (OSError,ValueError,KeyError,TypeError):return
    try:
        from .launcher_refresh import refresh_root_launcher
        if refresh_root_launcher(root):log.info("Root launcher upgraded; startup recovery is available.")
    except (OSError,ValueError):log.info("Root launcher upgrade deferred safely",exc_info=True)
    try:
        result=prune_old_versions(root,require_lineage=True);count=clean_stale_downloads(root)
        log.info("Update cleanup: retired=%d preserved=%d bytes=%d stale=%d",len(result["removed"]),len(result["skipped"]),result["bytes"],count)
        return result
    except (OSError,ValueError):log.info("Update cleanup deferred safely",exc_info=True)
