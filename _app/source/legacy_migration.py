"""One-time, explicit, read-only R4 import into a fresh manual installation.

The caller must have validated the installed source and reserved its writer
lease. No legacy process is stopped, no legacy file is written, and no
automatic updater edge is authorized by this module.
"""
from __future__ import annotations
import ctypes, hashlib, json, math, os, re, shutil, stat, tempfile, uuid
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
import datetime as _dt

R4_EXE = "a5f82af44489136e10da25ba9821e0a188e23250679f00b462a862df3a6b9b59"
R4_MANIFEST = "b96ff62a603be4f622d768444e0a92f010dfe4c8ac284d81b423825d228fe218"
R4_COMMIT = "public-portable-original-onboarding-preview"
RECEIPT = ".staratlas-legacy-import-v1.json"
LOCK = ".staratlas-legacy-import.lock"
STAGE = ".staratlas-legacy-import-stage-"
MAX_FILE = 64 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_ENTRIES = 4096
MARGIN = 64 * 1024**2
HEX32 = re.compile(r"[0-9a-f]{32}")
ALLOW = frozenset({
    "user_progress.json","progress.json","user_progress.bak","progress.bak",
    "toast_display_mode.txt","toast_layout.json","kibo_sound.txt",
    "nearby_hint_mode.txt","nearby_hint_seconds.txt","nearby_vector_mode.txt",
    "exploration_preview.txt","collectible_compass.json","ui_window_preferences.json",
    "ui_text_preferences.json","capture_visibility.json","first_use_dismissed.json",
    "game_menu_mode.txt","floating_map.json","flight_terrain_preferences.json",
    "guide_reference_preferences.json","family_index_preferences.json","route_list_heights.json",
    "catalog_preferences.json","route_catalog_bookmarks.json","guide_route_metadata.json",
    "workshop_access.json","workshop_public_cache.json","farm-timers.json",
    "update_ui_preferences.json","gps_route.json","manual_warp_preferences.json",
    "recent_route_drafts.json",
})
PATTERN = re.compile(r"(?:named_filter_sets|manual_route_queue|rare_estimates)-[0-9a-f]{32}-(?:default|[0-9a-f]{32})\.json")
DIRS = frozenset({"catalog_imports","route_catalog","local_assets"})
SKIP = frozenset({"active_instance.json","ui_startup_guard.json","update_channel_v1.json",
    "update_events.jsonl","failed_update.json","user_progress.corrupt.bak","progress.corrupt.bak",
    "logs","archived-update-logs"})

class Rejected(ValueError):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code

class Cancelled(Exception):
    pass

def require(ok, code, message):
    if not ok: raise Rejected(code, message)

def plain(path, directory=None):
    st = Path(path).lstat()
    require(not stat.S_ISLNK(st.st_mode) and not getattr(st,"st_file_attributes",0)&0x400,
            "linked_path","연결된 폴더나 파일은 가져올 수 없습니다.")
    if stat.S_ISREG(st.st_mode):
        require(st.st_nlink == 1,"hardlink","여러 위치에 연결된 파일은 가져올 수 없습니다.")
    require(stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode),"not_plain","일반 파일과 폴더만 사용할 수 있습니다.")
    if directory is not None:
        require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode),
                "wrong_type","파일 또는 폴더 형식이 다릅니다.")
    return st

def chain(path):
    p=Path(os.path.abspath(path))
    require(os.name=="nt" and p.drive and not p.drive.startswith("\\\\"),
            "local_only","로컬 Windows 폴더를 선택해 주세요.")
    for q in reversed((p,*p.parents)):
        try: plain(q)
        except FileNotFoundError: pass
    return p

def relative(name):
    require(isinstance(name,str) and 0<len(name)<=512 and "\\" not in name and ":" not in name,
            "path","파일 경로가 올바르지 않습니다.")
    reserved={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
    for part in name.split("/"):
        require(part not in ("",".","..") and not part.endswith(("."," "))
                and part.split(".")[0].upper() not in reserved
                and not any(ord(c)<32 or c in '<>"|?*' for c in part),
                "path","파일 경로가 올바르지 않습니다.")
    return name.split("/")

def _kernel():
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR);k.CreateMutexW.restype=wintypes.HANDLE
    k.ReleaseMutex.argtypes=(wintypes.HANDLE,);k.CloseHandle.argtypes=(wintypes.HANDLE,)
    k.CreateFileW.argtypes=(wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
    k.CreateFileW.restype=wintypes.HANDLE
    k.GetFinalPathNameByHandleW.argtypes=(wintypes.HANDLE,wintypes.LPWSTR,wintypes.DWORD,wintypes.DWORD)
    k.GetFinalPathNameByHandleW.restype=wintypes.DWORD
    return k

@contextmanager
def _mutex(name):
    k=_kernel();ctypes.set_last_error(0)
    h=k.CreateMutexW(None,True,name);err=ctypes.get_last_error()
    require(bool(h),"lock_unknown","기존 실행 상태를 확인할 수 없습니다.")
    if err==183:
        k.CloseHandle(h)
        raise Rejected("legacy_running","StarAtlas를 완전히 종료한 뒤 다시 시도해 주세요.")
    try: yield
    finally:k.ReleaseMutex(h);k.CloseHandle(h)

@contextmanager
def legacy_guard(root):
    # R4 uses .NET ToUpperInvariant. The uncased ranges below were
    # checked against the Windows .NET Framework implementation.
    s=str(chain(root)).rstrip("\\")
    ranges=((0x1100,0x11ff),(0x3130,0x318f),(0xac00,0xd7a3),
            (0x4e00,0x9fff),(0x3040,0x309f),(0x30a0,0x30ff))
    require(all(c.isascii() or any(lo<=ord(c)<=hi for lo,hi in ranges) for c in s),
            "root_identity","이전 폴더 경로의 실행 잠금을 확인할 수 없습니다. 지원되는 경로에서 시도해 주세요.")
    digest=hashlib.sha256(s.upper().encode("utf8")).hexdigest()
    with _mutex("Local\\StarAtlasSourcePortable-"+digest):
        with _mutex("Local\\APStarAtlasOverlay_SingleInstance_v1"):
            yield

@contextmanager
def read_handle(path):
    """Read with FILE_SHARE_READ only, refusing reparse and redirected paths."""
    import msvcrt
    p=chain(path);before=plain(p,False);k=_kernel()
    h=k.CreateFileW(str(p),0x80000000,1,None,3,0x00200000,None)
    if h==ctypes.c_void_p(-1).value:
        raise Rejected("unreadable","기존 기록을 안전하게 읽을 수 없습니다. 권한이나 파일 잠금을 확인해 주세요.")
    fd=None
    try:
        buf=ctypes.create_unicode_buffer(32768)
        n=k.GetFinalPathNameByHandleW(h,buf,len(buf),0)
        require(0<n<len(buf),"path","파일 경로를 확인할 수 없습니다.")
        final=buf.value
        if final.startswith("\\\\?\\"):final=final[4:]
        require(os.path.normcase(os.path.abspath(final))==os.path.normcase(str(p)),
                "linked_path","연결된 파일 경로는 사용할 수 없습니다.")
        fd=msvcrt.open_osfhandle(h,os.O_RDONLY|os.O_BINARY);h=None
        with os.fdopen(fd,"rb") as f:
            fd=None
            st=os.fstat(f.fileno())
            require(st.st_nlink==1 and (st.st_dev,st.st_ino)==(before.st_dev,before.st_ino),
                    "source_changed","읽는 동안 파일이 바뀌었습니다.")
            yield f
    finally:
        if fd is not None:os.close(fd)
        if h is not None:k.CloseHandle(h)

def read_bytes(path,limit):
    with read_handle(path) as f:raw=f.read(limit+1)
    require(len(raw)<=limit,"too_large","기록 파일이 허용 크기를 넘습니다.")
    return raw

def _json(raw):
    def pairs(items):
        d={}
        for k,v in items:
            require(k not in d,"invalid_progress","중복된 기록 항목이 있습니다.")
            d[k]=v
        return d
    try:return json.loads(raw.decode("utf-8-sig"),object_pairs_hook=pairs,
                           parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
    except (ValueError,UnicodeError) as e:raise Rejected("invalid_progress","기록 형식을 확인할 수 없습니다.") from e

def _finite_nonneg(v) -> bool:
    return type(v) in (int, float) and v == v and v >= 0 and v not in (float("inf"),)
def validate_progress_doc(doc) -> dict:
    """Mirror R4 database.py _prepare_profile/_load_or_init_progress acceptance."""
    if not isinstance(doc, dict):
        raise Rejected("invalid_progress", "진행 기록 파일 형식이 올바르지 않습니다.", "not-object")
    active = doc.get("active_profile_id", "default")
    names = doc.get("profile_names", {"default": "默认账号"})
    inactive = doc.get("inactive_profiles", {})
    if not isinstance(names, dict) or not names or active not in names or not isinstance(inactive, dict):
        raise Rejected("invalid_progress", "계정 목록이 손상되었습니다.", "profile-index")
    if set(inactive) != set(names) - {active}:
        raise Rejected("invalid_progress", "계정 목록과 저장된 계정이 일치하지 않습니다.", "profile-mismatch")
    for pid, name in names.items():
        if pid != "default" and not (isinstance(pid, str) and HEX32.fullmatch(pid)):
            raise Rejected("invalid_progress", "계정 식별자가 올바르지 않습니다.", str(pid))
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 32 or not name.strip().isprintable():
            raise Rejected("invalid_progress", "계정 이름이 올바르지 않습니다.", str(pid))
    install_id = doc.get("install_id")
    if install_id is not None and not (isinstance(install_id, str) and HEX32.fullmatch(install_id)):
        raise Rejected("invalid_progress", "설치 식별자가 올바르지 않습니다.", "install_id")

    def check_profile(label: str, data: dict):
        if not isinstance(data, dict):
            raise Rejected("invalid_progress", "계정 데이터가 올바르지 않습니다.", label)
        done, undone, history = data.get("done_map", {}), data.get("verified_undone", {}), data.get("auto_history", [])
        if not isinstance(done, dict) or not isinstance(undone, dict) or not isinstance(history, list):
            raise Rejected("invalid_progress", "완료 기록 형식이 올바르지 않습니다.", label)
        for pid, rec in done.items():
            if (not isinstance(pid, str) or not pid or not isinstance(rec, dict)
                    or rec.get("poi_id") != pid or not isinstance(rec.get("name"), str)
                    or not isinstance(rec.get("source"), str) or not _finite_nonneg(rec.get("ts"))):
                raise Rejected("invalid_progress", "완료 기록 항목이 손상되었습니다.", f"{label}:{pid}")
        for pid, ts in undone.items():
            if not isinstance(pid, str) or not pid or pid in done or not _finite_nonneg(ts):
                raise Rejected("invalid_progress", "미완료 표시가 손상되었습니다.", f"{label}:{pid}")
        for rec in history:
            if not isinstance(rec, dict) or not isinstance(rec.get("poi_id"), str):
                raise Rejected("invalid_progress", "자동 기록 항목이 손상되었습니다.", label)
        key = data.get("daily_chest_reset_key")
        if key is not None:
            if not isinstance(key, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", key):
                raise Rejected("invalid_progress", "일일 초기화 날짜가 올바르지 않습니다.", label)
            try:
                _dt.date.fromisoformat(key)
            except ValueError as e:
                raise Rejected("invalid_progress", "일일 초기화 날짜가 올바르지 않습니다.", label) from e

    check_profile("active", doc)
    for pid, data in inactive.items():
        check_profile(str(pid), data)
    # Canonical JSON round-trip (reject NaN/inf and broken unicode early).
    try:
        json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError) as e:
        raise Rejected("invalid_progress", "진행 기록에 저장할 수 없는 값이 있습니다.", "json") from e
    return {"profiles": len(names), "done_active": len(doc.get("done_map", {})),
            "install_id": install_id or ""}

def legacy_root(selected, target):
    old=chain(selected);new=chain(target)
    plain(old,True);plain(new,True)
    require(old!=new and old not in new.parents and new not in old.parents,
            "nested","기존 폴더와 새 폴더는 서로 다른 위치에 있어야 합니다.")
    # Only the exact R4 portable root is accepted, not a guessed child.
    require(not any((old/n).exists() for n in (".staratlas-portable.json","active-version.json","staratlas-versions")),
            "wrong_root","기록을 가져올 기존 R4 폴더를 선택해 주세요.")
    require(hashlib.sha256(read_bytes(old/"StarAtlas.exe",1024**2)).hexdigest()==R4_EXE
            and hashlib.sha256(read_bytes(old/"_app/clean-source-manifest.json",2*1024**2)).hexdigest()==R4_MANIFEST,
            "wrong_root","확인된 R4 포터블 폴더가 아닙니다.")
    installed=old/"_app/StarAtlas-Manual"
    receipt=_json(read_bytes(installed/".staratlas-clean-manual.json",2*1024**2))
    require(isinstance(receipt,dict) and receipt.get("schema")=="staratlas-clean-manual-v1"
            and receipt.get("source_commit")==R4_COMMIT,
            "wrong_root","기존 R4 설치 정보를 확인할 수 없습니다.")
    state=installed/"state";chain(state);plain(state,True)
    return old,state

_open_target = None

@contextmanager
def startup_window(installed):
    """Only the already-reserved startup may offer import before writers start."""
    global _open_target
    import manual_update_entry as entry
    p=chain(installed)
    require(entry._reserved==p and entry._entered and _open_target is None
            and not os.path.lexists(p/"state"),"target","새 설치의 초기 기록만 가져올 수 있습니다.")
    _open_target=p
    try:yield
    finally:_open_target=None

def target_layout(installed):
    import manual_update_entry as entry
    p=chain(installed)
    require(p.name=="StarAtlas-Manual" and p.parent.name=="_app",
            "target","새 포터블 설치 경로를 확인할 수 없습니다.")
    require(entry._reserved==p and entry._entered and _open_target==p,"target",
            "새 설치의 기록 보호 잠금을 확인할 수 없습니다.")
    receipt=_json(read_bytes(p/".staratlas-clean-manual.json",2*1024**2))
    manifest=_json(read_bytes(p/"clean-source-manifest.json",2*1024**2))
    require(isinstance(receipt,dict) and isinstance(manifest,dict)
            and receipt.get("schema")=="staratlas-clean-manual-v1"
            and receipt.get("update_policy")=="manual"
            and receipt.get("source_commit")==manifest.get("commit"),
            "target","새 설치 확인 정보가 일치하지 않습니다.")
    return p.parent.parent,p,p/"state"

def _known_skip(name):
    return name in SKIP or name.endswith(".tmp") or name.startswith(".staratlas-legacy-")

def scan(state):
    """Bounded metadata scan. Unknown data blocks import instead of being lost."""
    rows={}; skipped=[]; seen=set(); total=0; count=0
    def visit(folder, prefix=""):
        nonlocal total,count
        chain(folder)
        with os.scandir(folder) as it: entries=sorted(it,key=lambda x:x.name.casefold())
        for e in entries:
            count+=1
            require(count<=MAX_ENTRIES,"too_many","기록 파일이 너무 많습니다.")
            name=e.name;rel=prefix+name;relative(rel)
            key=rel.casefold()
            require(key not in seen,"case_collision","이름의 대소문자가 충돌합니다.")
            seen.add(key)
            p=folder/name;st=plain(p)
            if _known_skip(name):
                skipped.append(rel);continue
            if not prefix and name in DIRS:
                plain(p,True);visit(p,rel+"/");continue
            if prefix and stat.S_ISDIR(st.st_mode):
                visit(p,rel+"/");continue
            allowed=(name in ALLOW or PATTERN.fullmatch(name)) if not prefix else Path(name).suffix.lower()==".json"
            if prefix.startswith("local_assets/") and not stat.S_ISDIR(st.st_mode):
                allowed=Path(name).suffix.lower() in (".png",".webp")
            require(allowed,"unknown_data","알 수 없는 기록이 있어 가져오기를 중단했습니다. 원본은 그대로 유지됩니다.")
            plain(p,False)
            require(st.st_size<=MAX_FILE,"too_large","기록 파일이 너무 큽니다.")
            total+=st.st_size
            require(total<=MAX_TOTAL,"too_large","가져올 기록이 허용 용량을 넘습니다.")
            rows[rel]=(st.st_size,st.st_mtime_ns,st.st_dev,st.st_ino)
    visit(state)
    # Portable discovery also accepts the sibling <installed>/route_catalog.
    # Normalize that user catalog into state/route_catalog in the new install,
    # which is the first supported discovery location. Never merge two roots.
    sibling=state.parent/"route_catalog"
    try:plain(sibling,True);has_sibling=True
    except FileNotFoundError:has_sibling=False
    if has_sibling:
        require(not any(k=="route_catalog" or k.startswith("route_catalog/") for k in seen),
                "catalog_conflict","기존 지도 경로 폴더가 두 곳에 있어 가져오기를 중단했습니다.")
        chain(sibling);seen.add("route_catalog");visit(sibling,"route_catalog/")
    require("user_progress.json" in rows or "progress.json" in rows,"no_progress",
            "기존 진행 기록을 찾지 못했습니다.")
    return rows,skipped,total

def preview(selected, installed):
    root,_,state=target_layout(installed)
    old,src=legacy_root(selected,root)
    require(not (src/"active_instance.json").exists(),"legacy_running",
            "기존 StarAtlas를 트레이에서 완전히 종료한 뒤 다시 시도해 주세요.")
    rows,skipped,total=scan(src)
    return {"files":len(rows),"bytes":total,"skipped":len(skipped)}

@contextmanager
def _lock(root):
    p=root/LOCK;token=uuid.uuid4().hex
    try:
        with p.open("xb") as f:
            f.write(token.encode("ascii"));f.flush();os.fsync(f.fileno())
    except FileExistsError as e:
        raise Rejected("import_locked","가져오기 잠금이 있습니다. 기존 잠금은 삭제하지 않습니다. 새 빈 포터블 폴더에서 다시 시도해 주세요.") from e
    try:yield
    finally:
        try:
            if read_bytes(p,128)==token.encode("ascii"):
                chain(p);p.unlink()
        except (OSError,Rejected):pass

def source_file(state,rel):
    parts=relative(rel)
    if parts[0]=="route_catalog" and not os.path.lexists(state/"route_catalog"):
        return (state.parent/"route_catalog").joinpath(*parts[1:])
    return state.joinpath(*parts)

def _copy(src,dst,expected,cancel):
    h=hashlib.sha256();size=0
    dst.parent.mkdir(parents=True,exist_ok=True)
    with read_handle(src) as inp,dst.open("xb") as out:
        st=os.fstat(inp.fileno())
        require((st.st_size,st.st_mtime_ns,st.st_dev,st.st_ino)==expected,
                "source_changed","기존 기록이 바뀌었습니다. 다시 시도해 주세요.")
        for b in iter(lambda:inp.read(1024**2),b""):
            if cancel():raise Cancelled()
            size+=len(b);require(size<=expected[0],"source_changed","기존 기록이 바뀌었습니다.")
            h.update(b);out.write(b)
        out.flush();os.fsync(out.fileno())
    require(size==expected[0],"source_changed","기존 기록이 바뀌었습니다.")
    return h.hexdigest()

def _hash(path,expected,cancel):
    h=hashlib.sha256();size=0
    with read_handle(path) as f:
        st=os.fstat(f.fileno())
        require((st.st_size,st.st_mtime_ns,st.st_dev,st.st_ino)==expected,
                "source_changed","기존 기록이 바뀌었습니다.")
        for b in iter(lambda:f.read(1024**2),b""):
            if cancel():raise Cancelled()
            size+=len(b);h.update(b)
    require(size==expected[0],"source_changed","기존 기록이 바뀌었습니다.")
    return h.hexdigest()

def _remove_own_stage(stage,parent,identity,allowed):
    # Refuse cleanup if the directory was replaced or contains unexpected
    # entries. Leave uncertain staging data for explicit user recovery.
    if stage.parent!=parent or not stage.name.startswith(STAGE):return
    try:
        chain(stage);st=plain(stage,True)
        if (st.st_dev,st.st_ino)!=identity:return
        files=set(allowed)|{RECEIPT}
        dirs={str(p) for n in files for p in Path(n).parents if str(p)!="."}
        for root,sub,items in os.walk(stage,followlinks=False):
            for n in sub:
                p=Path(root)/n;plain(p,True)
                if str(p.relative_to(stage)) not in dirs:return
            for n in items:
                p=Path(root)/n;plain(p,False)
                if p.relative_to(stage).as_posix() not in files:return
        shutil.rmtree(stage)
    except (OSError,Rejected):pass

def import_records(selected,installed,*,consent=False,cancel=lambda:False,progress=lambda n,t:None):
    require(consent is True,"consent","가져오기를 먼저 확인해 주세요.")
    root,dest,state=target_layout(installed)
    old,src=legacy_root(selected,root)
    with _lock(root),legacy_guard(old):
        chain(state)
        if state.exists():
            receipt=state/RECEIPT
            if receipt.is_file():
                doc=_json(read_bytes(receipt,4*1024**2))
                require(isinstance(doc,dict) and doc.get("schema")=="staratlas-legacy-import-v1",
                        "target_not_empty","새 폴더에 이미 기록이 있습니다.")
                return {"status":"already_imported"}
            raise Rejected("target_not_empty","새 폴더에 이미 기록이 있습니다. 덮어쓰지 않습니다.")
        require(not os.path.lexists(src/"active_instance.json"),"legacy_running",
                "기존 StarAtlas를 트레이에서 완전히 종료한 뒤 다시 시도해 주세요.")
        rows,skipped,total=scan(src)
        main="user_progress.json" if "user_progress.json" in rows else "progress.json"
        require(rows[main][0]<=16*1024**2,"too_large","진행 기록 파일이 너무 큽니다.")
        validate_progress_doc(_json(read_bytes(src/main,16*1024**2)))
        require(shutil.disk_usage(root).free>=total+MARGIN,"disk","저장 공간이 부족합니다.")
        stage=Path(tempfile.mkdtemp(prefix=STAGE,dir=dest.parent))
        st=plain(stage,True);stage_identity=(st.st_dev,st.st_ino)
        try:
            hashes={}
            for i,(rel,st) in enumerate(rows.items(),1):
                if cancel():raise Cancelled()
                parts=relative(rel)
                hashes[rel]=_copy(source_file(src,rel),stage.joinpath(*parts),st,cancel)
                progress(i,len(rows))
            validate_progress_doc(_json(read_bytes(stage/main,16*1024**2)))
            after,skip2,_=scan(src)
            require(after==rows and skip2==skipped and not os.path.lexists(src/"active_instance.json"),
                    "source_changed","기존 기록이 바뀌었습니다. 다시 시도해 주세요.")
            for rel,st in rows.items():
                require(_hash(source_file(src,rel),st,cancel)==hashes[rel],
                        "source_changed","기존 기록이 바뀌었습니다.")
                copied=stage.joinpath(*relative(rel))
                cst=plain(copied,False)
                require(_hash(copied,(cst.st_size,cst.st_mtime_ns,cst.st_dev,cst.st_ino),cancel)==hashes[rel],
                        "copy_mismatch","복사한 기록을 확인할 수 없습니다.")
            # The catalog preference contains an absolute index path. Rebase
            # only a verified copied index inside the old installation.
            rebased=False;preference_hash=None
            if "catalog_preferences.json" in rows:
                pref=stage/"catalog_preferences.json"
                doc=_json(read_bytes(pref,32768))
                require(isinstance(doc,dict),"invalid_preference","지도 설정 형식을 확인할 수 없습니다.")
                value=doc.get("index_path")
                if isinstance(value,str) and len(value)<=32767:
                    path=Path(value)
                    if path.is_absolute() and path.name=="index.json":
                        rel=None
                        for parent,prefix in ((src,""),(src.parent/"route_catalog","route_catalog/")):
                            try:rel=prefix+path.relative_to(parent).as_posix();break
                            except ValueError:pass
                        if rel is not None:
                            require(rel in rows,"missing_catalog","저장된 지도 목록을 확인할 수 없습니다.")
                            doc["index_path"]=str(state.joinpath(*relative(rel)))
                            data=json.dumps(doc,ensure_ascii=False,allow_nan=False).encode("utf8")
                            with pref.open("wb") as out:out.write(data);out.flush();os.fsync(out.fileno())
                            rebased=True;preference_hash=hashlib.sha256(data).hexdigest()
                        elif path.is_relative_to(old):
                            raise Rejected("missing_catalog","기존 폴더의 지도 목록을 찾을 수 없습니다.")
            receipt={"schema":"staratlas-legacy-import-v1","source":"R4",
                     "catalog_preference_rebased":rebased,"catalog_preference_sha256":preference_hash,
                     "files":[[n,rows[n][0],h] for n,h in hashes.items()],
                     "skipped_count":len(skipped)}
            data=json.dumps(receipt,ensure_ascii=False,separators=(",",":")).encode("utf8")
            require(len(data)<=4*1024**2,"too_many","가져올 기록이 너무 많습니다.")
            with (stage/RECEIPT).open("xb") as f:f.write(data);f.flush();os.fsync(f.fileno())
            if cancel():raise Cancelled()
            chain(dest);require(not os.path.lexists(state),"target_not_empty","새 폴더에 이미 기록이 있습니다.")
            os.rename(stage,state)  # Windows fails if the destination exists.
            stage=None
            return {"status":"imported","files":len(rows),"bytes":total,"skipped":len(skipped)}
        finally:
            if stage is not None:_remove_own_stage(stage,dest.parent,stage_identity,rows)
