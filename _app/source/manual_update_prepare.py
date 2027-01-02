"""Manual portable update preparation, deliberately NOT activation.

Trust is compiled into this reviewed helper, not supplied by the selected ZIP
or its manifest. The two pins are local QA preparation identities, not release
approval. No process, network, state migration, restart, or installed write.
"""
from __future__ import annotations
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path
import hashlib,io,json,os,re,shutil,stat,tempfile,zipfile
import clean_manual as cm
import manual_update_data as local
import manual_update_gate as gate

PREFIX="_app/source/"
MANIFEST="_app/"+cm.MANIFEST
LOCK="requirements-windows-py312.lock.txt"
RUNTIME_SHA="f9dad5bbd14035202bf9598e2032ac15d3036b6ab3e1acaaa13d3f9986168b82"
EXTRAS=frozenset(("StarAtlas.exe",MANIFEST,"_app/PORTABLE-README-KO.txt",
    "_app/launcher-source/BUILD.md","_app/launcher-source/PortableLauncher.cs",
    "_app/launcher-source/launcher.manifest"))
MAX_ZIP=8*1024**2
MAX_UNPACKED=16*1024**2
RESERVE=5*1024**3
class PrepareError(ValueError):pass
def require(value,message):
    if not value:raise PrepareError(message)
def sha(data):return hashlib.sha256(data).hexdigest()
@dataclass(frozen=True)
class Pin:
    identity:str
    archive_sha256:str
    archive_size:int
    manifest_sha256:str
    exe_sha256:str
    source_count:int
    lock_sha256:str
    resource_sha256:str
    runtime_sha256:str=RUNTIME_SHA
_L="1b2a0c9404e071b96351cf80f3326642e5f23c3c5708eec69b66978b740bc530"
_R="c8a42739064ef7f10e9571f85b0f9e65f990d433988ce7f630f07a1bcae2ed0c"
# Fixed forward edge. The selected archive cannot add a trust record.
_OLD=Pin("public-portable-bootstrap-r3-preview","a0a478e68203001a9fd0c98c635becad81d9dddb24eeeecf81ca5da4e3ac5bf5",1030420,
    "9ce989ade7df97760a605ac9c3f487729a82718e674587f35460b9bca88b7b5a","0fea23bcd2c2e9a9150c56aff01e3453b8d2ce1623c32bc99fa12b689eaae859",198,_L,_R)
_NEW=Pin("public-portable-bootstrap-r3-group-preview","edaf23dd58f2da4a9a70190835af95e6455f5fb58786627ad5845be7ad08e1d8",1049333,
    "dddc406b0ce9bb1a6506bddf9d173eb284ae7d54fd635a7a86cbaf1f090c2da6","d2a3cea448a9b089a9724134394aa7eb282870f3b7fa225aaafc6f90753e1013",201,_L,_R)
@dataclass(frozen=True)
class Plan:
    source: str
    target: str
    target_archive_sha256: str
    target_manifest_sha256: str
    resources_bytes: int
    staging_bytes: int
    runtime_marker_matches: bool
    # Marker equality alone is NOT a successful runtime execution probe.
    runtime_probe_required: bool=True
    activation_supported: bool=False

def _read(path,cap):
    path=cm.chain(path)
    require(path.is_file(),"파일 없음")
    with path.open("rb") as f:b=f.read(cap+1)
    require(len(b)<=cap,"파일 크기 초과")
    return b

def _manifest(raw,pin):
    require(sha(raw)==pin.manifest_sha256,"검토된 소스 목록과 불일치")
    obj,rows=cm.parse_source_manifest(raw)
    require(obj.get("commit")==pin.identity and obj.get("public_distribution_approved") is False
            and len(rows)==pin.source_count,"지원하지 않는 소스")
    return rows

def _archive(path,pin):
    # One bounded immutable read: no hash-then-reopen race with selected file.
    raw=_read(path,MAX_ZIP)
    require(len(raw)==pin.archive_size and sha(raw)==pin.archive_sha256,"검토되지 않은 업데이트 ZIP")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        files={};seen=set();parts={};total=0
        require(len(z.infolist())==pin.source_count+len(EXTRAS),"ZIP 항목 수 불일치")
        for i in z.infolist():
            n=i.filename;p=cm.relpath(n)
            require(p.as_posix()==n and not i.is_dir() and not (i.flag_bits&1)
                and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG),"안전하지 않은 ZIP 항목")
            key=n.casefold()
            require(key not in seen,"중복 ZIP 항목");seen.add(key)
            for j in range(1,len(p.parts)+1):
                prefix="/".join(p.parts[:j]);k=prefix.casefold()
                require(parts.setdefault(k,prefix)==prefix,"대소문자 경로 충돌")
            total+=i.file_size
            require(0<=i.file_size<=MAX_UNPACKED and total<=MAX_UNPACKED,"압축 해제 크기 초과")
            data=z.read(i);require(len(data)==i.file_size,"ZIP 크기 불일치")
            files[n]=data
        require(all(not any("/".join(n.split("/")[:j]).casefold() in seen for j in range(1,len(n.split("/")))) for n in files),"파일/폴더 충돌")
        rows=_manifest(files[MANIFEST],pin)
        require(set(files)==EXTRAS|{PREFIX+str(e.path) for e,_ in rows},"검토 범위 밖 ZIP 항목")
        for e,_ in rows:
            b=files[PREFIX+str(e.path)]
            require(len(b)==e.size and sha(b)==e.sha256,"소스 바이트 불일치")
        require(sha(files["StarAtlas.exe"])==pin.exe_sha256 and sha(files[PREFIX+LOCK])==pin.lock_sha256
                and sha(files[PREFIX+cm.PINS])==pin.resource_sha256,"실행기/런타임/자료 목록 불일치")
        # This is not an executable verification by running the executable.
        return files

def _regular_tree(root,*,skip_state=False):
    root=cm.chain(root);require(root.is_dir(),"폴더 없음")
    files=set();stack=[root];count=0
    while stack:
        d=stack.pop()
        with os.scandir(d) as entries:
            for item in entries:
                p=Path(item.path);count+=1
                require(count<=20000 and cm.plain(p),"연결 파일/폴더 또는 너무 많은 항목")
                if skip_state and p.parent==root and p.name in local.LOCAL_DIRS:
                    require(item.is_dir(follow_symlinks=False),"상태 폴더 아님")
                    # Intentionally do not enumerate any recognized local data.
                    continue
                if item.is_dir(follow_symlinks=False):stack.append(p)
                else:
                    require(item.is_file(follow_symlinks=False),"일반 파일 아님")
                    files.add(p.relative_to(root).as_posix())
    return files

def _installed(root,pin):
    root=cm.chain(root);app=cm.chain(root/"_app");source=cm.chain(app/"source")
    installed=cm.chain(app/"StarAtlas-Manual")
    require(root.is_dir() and not any((root/n).exists() for n in
        ("active-version.json",".staratlas-portable.json","staratlas-versions","BUILD_PROVENANCE.json")),"지원하지 않는 설치 구조")
    require(sha(_read(root/"StarAtlas.exe",1024**2))==pin.exe_sha256,"지원하지 않는 실행기")
    m=_read(app/cm.MANIFEST,2*1024**2);rows=_manifest(m,pin)
    allowed={str(e.path) for e,_ in rows}
    require(_regular_tree(source)==allowed,"설치 원본에 검토되지 않은 파일")
    for e,_ in rows:cm.copy_exact(cm.safe(source,e.path),e)
    require(_read(installed/cm.MANIFEST,2*1024**2)==m,"설치 소스 목록 불일치")
    require(sha(_read(source/LOCK,1024**2))==pin.lock_sha256 and sha(_read(source/cm.PINS,2*1024**2))==pin.resource_sha256,"설치 잠금 불일치")
    # Unknown program-local files are refused rather than guessed safe.
    r=cm.validate(installed);resources=cm.receipt_paths(r["resources"])
    require(_regular_tree(installed,skip_state=True)==allowed|resources|{cm.MANIFEST,cm.RECEIPT,".manual-python-path.txt"},"검토되지 않은 프로그램 파일; 별도 보존 검토 필요")
    require(cm.chain(installed/"state").is_dir(),"기존 기록 폴더 없음")
    runtime=cm.chain(root/"_runtime")
    marker=pin.runtime_sha256.encode()+b"\n"+pin.lock_sha256.encode()+b"\n"
    require(_read(runtime/"ready.txt",1024)==marker and cm.chain(runtime/"python/python.exe").is_file(),"실행 환경 재사용 조건 불일치")
    return installed,r

def _inspect(root,archive):
    # All source identity and target compatibility checks are read-only.
    require((_OLD.lock_sha256,_OLD.resource_sha256,_OLD.runtime_sha256)==
            (_NEW.lock_sha256,_NEW.resource_sha256,_NEW.runtime_sha256),"런타임/자료 변경은 지원하지 않음")
    files=_archive(archive,_NEW)
    old,receipt=_installed(root,_OLD)
    seen=set(receipt["resources"])
    size=sum(e.size for e,_ in cm.resources(old) if str(e.path) in seen)
    stage_size=sum(map(len,files.values()))*2+size+16*1024**2
    return old,receipt,files,Plan(_OLD.identity,_NEW.identity,_NEW.archive_sha256,_NEW.manifest_sha256,size,stage_size,True)

def inspect_update(root,archive):
    """Plan only; never reads state contents, downloads, or starts a process."""
    return _inspect(root,archive)[3]

def _write(path,b):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:f.write(b);f.flush();os.fsync(f.fileno())

def _stage_members(files):
    # No runnable launcher in preparation. Its exact bytes are inert payload.
    return {("launcher.payload" if n=="StarAtlas.exe" else n):b for n,b in files.items()}

def _verify_stage(root,path,files,receipt):
    expected=_stage_members(files)
    for n,b in expected.items():require(_read(path/n,len(b))==b,"준비 파일 변조")
    app=path/"_app";installed=app/"StarAtlas-Manual"
    require(_read(installed/cm.MANIFEST,2*1024**2)==files[MANIFEST],"준비 목록 변조")
    r=cm.validate(installed)
    require(set(r["resources"])==set(receipt["resources"]),"선택 자료 보존 불일치")
    _,rows=cm.source_rows(installed/cm.MANIFEST)
    names={str(e.path) for e,_ in rows}|set(r["resources"])|{cm.MANIFEST,cm.RECEIPT,".manual-python-path.txt"}
    require(not any(os.path.lexists(installed/n) for n in local.LOCAL_DIRS),"준비 폴더에 로컬 기록이 존재함")
    local.verify_binding(root,installed)
    require(_regular_tree(installed)==names,"준비 설치에 알 수 없는 파일")
    all_expected=set(expected)|{"_app/StarAtlas-Manual/"+n for n in names}
    # prepare receipt itself is checked below rather than used as authority.
    return all_expected

@contextmanager
def _prepare_lock(root):
    """Serialize preparation for one canonical root, NOT the live-app mutex."""
    require(os.name=="nt","Windows 포터블 준비만 지원")
    import ctypes
    from ctypes import wintypes
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR)
    k.CreateMutexW.restype=wintypes.HANDLE
    k.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD)
    k.WaitForSingleObject.restype=wintypes.DWORD
    k.ReleaseMutex.argtypes=(wintypes.HANDLE,)
    k.ReleaseMutex.restype=wintypes.BOOL
    k.CloseHandle.argtypes=(wintypes.HANDLE,)
    k.CloseHandle.restype=wintypes.BOOL
    name="Local\\StarAtlasManualPrepare-"+sha(gate._invariant_upper(str(gate.root_identity(root))).encode("utf8"))
    handle=k.CreateMutexW(None,False,name)
    require(bool(handle),"준비 잠금 생성 실패")
    owned=False
    try:
        result=k.WaitForSingleObject(handle,0)
        # An abandoned preparation has no installed writes to recover.
        # Pending directories are inert and are never reused automatically.
        require(result in (0,0x80),"같은 설치의 준비 작업이 진행 중이거나 잠금 오류")
        owned=True
        yield
    finally:
        if owned:k.ReleaseMutex(handle)
        k.CloseHandle(handle)

def prepare_update(root,archive,*,consent=False):
    """Create a non-runnable sibling preparation only; no application cutover.

    A trusted UI must bind consent to the displayed Plan and selected root.
    This flag is not a production shutdown authorization. The original app may
    remain running: no state file is opened and the current install is never
    written. The preparation mutex is distinct from the launcher's app mutex.
    """
    require(consent is True,"명시적인 준비 동의 필요")
    root=cm.chain(root)
    require(root.is_dir(),"설치 폴더 없음")
    with _prepare_lock(root):
        return _prepare_locked(root,archive)

def _prepare_locked(root,archive):
    old,receipt,files,plan=_inspect(root,archive)
    require(shutil.disk_usage(root.parent).free>=RESERVE+plan.staging_bytes,"저장 공간 부족")
    pending=Path(tempfile.mkdtemp(prefix=".staratlas-prepare-pending-",dir=root.parent))
    # On error keep the incomplete stage inert for diagnostics, never delete
    # or reuse an unknown directory. A ready marker is not an activation right.
    for n,b in _stage_members(files).items():_write(pending/n,b)
    app=pending/"_app"
    cm.install(app/"source",old,app/"StarAtlas-Manual",app/cm.MANIFEST,authorized=True)
    local.bind_stage(root,app/"StarAtlas-Manual")
    expected=_verify_stage(root,pending,files,receipt)
    require(_regular_tree(pending)==expected,"알 수 없는 준비 파일")
    # Recheck old program/receipt before publishing readiness. No promise of
    # state quiescence or atomicity across the future multi-rename cutover.
    _,current=_installed(root,_OLD)
    require(current==receipt,"설치 자료 변경")
    require(shutil.disk_usage(root.parent).free>=RESERVE,"저장 공간 부족")
    _write(pending/"prepared.json",json.dumps({"schema":"staratlas-manual-prepared-v1","source":plan.source,
        "target":plan.target,"archive_sha256":plan.target_archive_sha256,"manifest_sha256":plan.target_manifest_sha256,
        "activation_supported":False},sort_keys=True,separators=(",",":")).encode())
    ready=pending.with_name(pending.name.replace("-pending-","-ready-",1))
    require(not ready.exists(),"준비 폴더 충돌");pending.rename(ready)
    return ready

def verify_prepared(root,archive,stage):
    """Reverify before using a preparation; no recovery/activation side effect."""
    root=cm.chain(root);stage=cm.chain(stage)
    require(stage.parent==root.parent and stage.name.startswith(".staratlas-prepare-ready-"),"완료되지 않은 준비")
    _,receipt,files,plan=_inspect(root,archive)
    expected=_verify_stage(root,stage,files,receipt)
    require(_regular_tree(stage)==expected|{"prepared.json"},"알 수 없는 준비 파일")
    require(json.loads(_read(stage/"prepared.json",4096))=={"schema":"staratlas-manual-prepared-v1","source":plan.source,
        "target":plan.target,"archive_sha256":plan.target_archive_sha256,"manifest_sha256":plan.target_manifest_sha256,
        "activation_supported":False},"준비 확인 정보 불일치")
    return plan
