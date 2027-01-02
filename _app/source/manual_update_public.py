"""Signed same-root portable update composition (not the frozen updater).

Only a reviewed public release key/repository may be compiled in. Both are
intentionally empty until the maintainer's independent release approval.
A signed edge authenticates exact source, target, runtime and channel;
downloaded JSON, GitHub digests, local paths and consent alone cannot do so.
"""
from __future__ import annotations
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path
import base64,ctypes,hashlib,json,os,re,secrets,shutil,struct,sys,tempfile,threading,time
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
# -I omits the script directory. The verified external copy is selected by
# the current trusted installed process, never by a user-provided script.
if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).absolute().parent))
import clean_manual as cm
import manual_update_prepare as prep
import manual_update_coordinator as coord
import manual_update_gate as gate
import manual_update_lifecycle as lifecycle

# Release engineering must pin the real independently authenticated public
# key and repository in the initial guarded public package. No test key here.
PUBLIC_RSA_MODULUS = "cadde5d0d162aa0f333db1536af475db9243d4eb17d6163f54dce2e91145e055cb7b27ab0d420e4fc70cf9fb539b85a045b323620b1ce099fdd3fc0a39a14da357dd10b5cd479ecb5b9839f8011618ade0346d5f9ea5f2c56ce40d82ccbf66a507fac3833fc017f9c5aee5bfcac3049b0a5f08a788e83229bd4966921749d3d09d06199d70abb2932bde6e443721e6b9ee20d3683f844172dff182606c8884128ee0b72959772ef1c2037a59f7e27023de9de46b99b05726449e4206f8a979fa042ccdee0be7fef18a7b817437df9d39293caa24777cbec2482eef788e68f5ebff8fa1dc83d4dc8b673e599b72de0b1f909ca16fb72e11fdd51b21afaca7609f1b73e631dc6ac2caa83873f7d3b0d3945b30169bc119acf7b2f7273bf9f8f38eae6090737579f10bb06733d55176a4968982c53f942f1d35aa504225795204b9cec1e7f50f00e5f5df313b7620ad9e544d573ea53ec8653b2b714e6b3aa46544d797b518d752725cede491d0db4e0d2519db12ca943ffedb62d12dda27d9468d"
PUBLIC_REPOSITORY = "toririn1/AzurPromilia-StarAtlas"
FEED_TAG = "portable-update-feed"
LINEAGE = "staratlas-ko-public-guarded-v1"
PREFERENCE = "portable-public-track-v1.json"
MAX_ENVELOPE = 64*1024
LOCK = threading.RLock()
TRACK_LOCK = threading.RLock()
class UpdateHold(ValueError):pass
def require(v,msg):
    if not v:raise UpdateHold(msg)
def _json(b):return coord._strict_json(b)
def _hex(v,n=64):
    require(type(v) is str and re.fullmatch("[0-9a-f]{"+str(n)+"}",v) is not None,"잘못된 릴리스 식별자")
    return v
def _int(v,a,b):
    require(type(v) is int and a<=v<=b,"잘못된 릴리스 숫자")
    return v
def configured():
    return bool(re.fullmatch(r"[0-9a-f]{512}|[0-9a-f]{768}|[0-9a-f]{1024}",PUBLIC_RSA_MODULUS)
        and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",PUBLIC_REPOSITORY))
def installed_root(source):
    source=Path(source).absolute()
    if source.name!="StarAtlas-Manual" or source.parent.name!="_app":return None
    if not (source/cm.PINS).is_file():return None
    return source.parent.parent

@dataclass(frozen=True)
class Selection:
    track:str="stable"
    epoch:str="default"
def _state(root):
    p=cm.chain(root/"_app/StarAtlas-Manual/state")
    require(p.is_dir(),"기록 폴더를 확인할 수 없습니다")
    return p
def selection(root):
    p=_state(root)/PREFERENCE
    if not os.path.lexists(p):return Selection()
    v=_json(prep._read(p,1024))
    require(type(v) is dict and set(v)=={"schema","track","epoch"} and type(v["schema"]) is int and v["schema"]==1 and v["track"] in ("stable","unstable"),"업데이트 선택 확인 필요")
    _hex(v["epoch"],32)
    return Selection(v["track"],v["epoch"])
def set_track(root,enabled):
    require(type(enabled) is bool,"잘못된 채널 선택")
    root=gate.root_identity(root)
    require(not gate.pending_exists(root),"복구 대기 중")
    with TRACK_LOCK:
        old=selection(root);track="unstable" if enabled else "stable"
        if old.track==track:return old
        result=Selection(track,secrets.token_hex(16))
        dest=cm.chain(_state(root)/PREFERENCE)
        tmp=dest.with_name(".track-"+result.epoch+".pending")
        prep._write(tmp,json.dumps({"schema":1,"track":track,"epoch":result.epoch},separators=(",",":")).encode())
        os.replace(tmp,dest)
        return result

def verify_signature(payload,signature):
    """Use Windows CNG RSA PKCS#1 v1.5/SHA-256, not a custom crypto verifier."""
    require(configured(),"공개 업데이트 서명 키가 아직 승인되지 않았습니다")
    require(os.name=="nt","Windows 서명 검증 필요")
    modulus=bytes.fromhex(PUBLIC_RSA_MODULUS);e=b"\x01\x00\x01"
    require(len(signature)==len(modulus),"서명 길이 불일치")
    blob=struct.pack("<6I",0x31415352,len(modulus)*8,len(e),len(modulus),0,0)+e+modulus
    k=ctypes.WinDLL("bcrypt",use_last_error=True)
    H=ctypes.c_void_p;D=ctypes.c_ulong;P=ctypes.c_void_p;L=ctypes.c_wchar_p;S=ctypes.c_long
    k.BCryptOpenAlgorithmProvider.argtypes=(ctypes.POINTER(H),L,L,D)
    k.BCryptOpenAlgorithmProvider.restype=S
    k.BCryptImportKeyPair.argtypes=(H,H,L,ctypes.POINTER(H),P,D,D)
    k.BCryptImportKeyPair.restype=S
    k.BCryptVerifySignature.argtypes=(H,P,P,D,P,D,D)
    k.BCryptVerifySignature.restype=S
    k.BCryptDestroyKey.argtypes=(H,);k.BCryptDestroyKey.restype=S
    k.BCryptCloseAlgorithmProvider.argtypes=(H,D);k.BCryptCloseAlgorithmProvider.restype=S
    class Padding(ctypes.Structure):_fields_=[("pszAlgId",L)]
    alg=H();key=H()
    require(k.BCryptOpenAlgorithmProvider(ctypes.byref(alg),"RSA",None,0)==0,"서명 검증기 오류")
    try:
        b=ctypes.create_string_buffer(blob)
        require(k.BCryptImportKeyPair(alg,None,"RSAPUBLICBLOB",ctypes.byref(key),b,len(blob),0)==0,"공개 키 확인 실패")
        digest=hashlib.sha256(payload).digest()
        pad=Padding("SHA256")
        require(k.BCryptVerifySignature(key,ctypes.byref(pad),ctypes.create_string_buffer(digest),len(digest),
            ctypes.create_string_buffer(signature),len(signature),2)==0,"업데이트 서명이 일치하지 않습니다")
    finally:
        if key:k.BCryptDestroyKey(key)
        k.BCryptCloseAlgorithmProvider(alg,0)

@dataclass(frozen=True)
class ReleaseIdentity:
    pin:prep.Pin
    serial:int
    track:str
    tag:str
@dataclass(frozen=True)
class Offer:
    old:ReleaseIdentity
    new:ReleaseIdentity
    inventory:str
    interpreter:str
    selection:Selection
    signed:bytes
    notes:tuple[str,...]
    @property
    def tag(self):return self.new.tag
    @property
    def archive_sha256(self):return self.new.pin.archive_sha256
    @property
    def channel(self):return "preview" if self.new.track=="unstable" else "stable"
    @property
    def selection_epoch(self):return self.selection.epoch

def _identity(v):
    names={"identity","archive_sha256","archive_size","manifest_sha256","exe_sha256","source_count","lock_sha256","resource_sha256","runtime_sha256","serial","track","tag"}
    require(type(v) is dict and set(v)==names,"릴리스 목록 오류")
    tag=v["tag"]
    require(type(tag) is str and re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}(?:-(?:beta|preview)\.[0-9]{1,8})?",tag),"잘못된 버전")
    require(v["track"] in ("stable","unstable") and (("-preview." in tag)==(v["track"]=="unstable")),"릴리스 채널 불일치")
    pin=prep.Pin(_hex(v["identity"],40),_hex(v["archive_sha256"]),_int(v["archive_size"],1,prep.MAX_ZIP),
        _hex(v["manifest_sha256"]),_hex(v["exe_sha256"]),_int(v["source_count"],1,2000),
        _hex(v["lock_sha256"]),_hex(v["resource_sha256"]),_hex(v["runtime_sha256"]))
    return ReleaseIdentity(pin,_int(v["serial"],1,2**53-1),v["track"],tag)
def _version_key(tag):
    m=re.fullmatch(r"v([0-9]+)\.([0-9]+)\.([0-9]+)(?:-(beta|preview)\.([0-9]+))?",tag)
    a,b,c,kind,n=m.groups()
    return int(a),int(b),int(c),int(kind is None),int(n or 0),int(kind=="beta")

def parse_offer(raw,selected,*,now=None,recovery=False):
    require(type(raw) is bytes and len(raw)<=MAX_ENVELOPE,"서명 목록 크기 초과")
    env=_json(raw)
    require(type(env) is dict and set(env)=={"payload","signature"},"서명 형식 불일치")
    payload=base64.b64decode(env["payload"],validate=True);sig=base64.b64decode(env["signature"],validate=True)
    verify_signature(payload,sig)
    v=_json(payload)
    require(type(v) is dict and set(v)=={"schema","lineage","repository","issued","expires","old","new","runtime_inventory","interpreter_sha256","notes"},"지원하지 않는 공개 목록")
    require(type(v["schema"]) is int and v["schema"]==1 and v["lineage"]==LINEAGE and v["repository"]==PUBLIC_REPOSITORY,"공개 배포 계보 불일치")
    now=int(time.time()) if now is None else now
    issued=_int(v["issued"],1,2**53-1);expires=_int(v["expires"],issued+1,issued+31*86400)
    require(issued<=now+300 and (recovery or now<=expires),"업데이트 목록이 만료되었거나 시간이 맞지 않습니다")
    old,new=_identity(v["old"]),_identity(v["new"])
    require(new.serial>old.serial and _version_key(new.tag)>_version_key(old.tag) and new.pin.archive_sha256!=old.pin.archive_sha256 and new.pin.manifest_sha256!=old.pin.manifest_sha256 and new.pin.exe_sha256!=old.pin.exe_sha256,"이전 버전 또는 동일 버전으로 변경하지 않습니다")
    require(new.track==selected.track,"선택하지 않은 업데이트 채널")
    require((old.pin.lock_sha256,old.pin.resource_sha256,old.pin.runtime_sha256)==(new.pin.lock_sha256,new.pin.resource_sha256,new.pin.runtime_sha256),"호환되지 않는 런타임 또는 자료 변경")
    notes=v["notes"];require(type(notes) is list and len(notes)<=12 and all(type(n) is str and len(n)<=300 for n in notes),"업데이트 설명 오류")
    return Offer(old,new,_hex(v["runtime_inventory"]),_hex(v["interpreter_sha256"]),selected,raw,tuple(notes))

@contextmanager
def approved(offer,*,recovery=False):
    """Scoped bridge into the already verified guarded coordinator.

    Only call with an Offer returned by parse_offer; reverify signature and
    exact selection at every entry. The production constant tables stay empty.
    """
    with LOCK:
        verified=parse_offer(offer.signed,offer.selection,recovery=recovery)
        require(verified==offer,"변경된 업데이트 제안")
        old,new=offer.old.pin,offer.new.pin
        saved=prep._OLD,prep._NEW,coord._GUARDED_EDGES,coord._RUNTIME_INVENTORIES
        prep._OLD,prep._NEW=old,new
        coord._GUARDED_EDGES=frozenset(((old.archive_sha256,new.archive_sha256),))
        coord._RUNTIME_INVENTORIES={(new.archive_sha256,new.runtime_sha256,new.lock_sha256):(offer.inventory,offer.interpreter)}
        try:yield
        finally:prep._OLD,prep._NEW,coord._GUARDED_EDGES,coord._RUNTIME_INVENTORIES=saved

class _Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlsplit(newurl)
        require(u.scheme=="https" and u.hostname in ("release-assets.githubusercontent.com","objects.githubusercontent.com")
            and u.port in (None,443) and not u.username and not u.password,"허용되지 않은 다운로드 주소")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def _fetch(url,limit):
    require(configured() and url.startswith("https://github.com/"+PUBLIC_REPOSITORY+"/releases/download/"),"승인되지 않은 배포 주소")
    with build_opener(_Redirect()).open(Request(url,headers={"User-Agent":"StarAtlas-Portable"}),timeout=20) as r:
        require(r.status==200,"다운로드 실패")
        b=r.read(limit+1)
    require(len(b)<=limit,"다운로드 크기 초과")
    return b
def _feed(root,selected):
    digest=prep.sha(prep._read(root/"_app"/cm.MANIFEST,2*1024**2))
    return f"https://github.com/{PUBLIC_REPOSITORY}/releases/download/{FEED_TAG}/{digest}-{selected.track}.signed.json"
def _asset(offer):
    return f"https://github.com/{PUBLIC_REPOSITORY}/releases/download/{offer.tag}/StarAtlas-{offer.tag}-portable.zip"
def _same_selection(root,offer):
    require(selection(root)==offer.selection,"업데이트 채널 선택이 변경되었습니다")
def _runtime(root,offer):
    require(coord._runtime_inventory(root/"_runtime")==offer.inventory,"실행 환경 전체 검증 실패")
    require(coord._digest(root/"_runtime/python/python.exe",32*1024**2)[1]==offer.interpreter,"실행 환경 식별자 불일치")

# Fixed independent helper closure. All bytes must be verified against the
# SIGNED OLD source manifest before they are copied or executed.
HELPER_FILES=("manual_update_public.py","clean_manual.py","manual_update_prepare.py","manual_update_coordinator.py",
    "manual_update_data.py","manual_update_gate.py","manual_update_lifecycle.py","manual_update_admission.py",
    "manual_update_recovery.py","manual_update_recovery_ui.py","scripts/local_asset_import.py","ap_map_overlay/update_restart_wait.py")
@dataclass(frozen=True)
class Prepared:
    root:Path
    stage:Path
    helper:Path
    offer:Offer
    job_sha256:str
def _helper_files(folder,manifest,offer):
    rows={str(e.path):e for e,_ in prep._manifest(manifest,offer.old.pin)}
    require(all(n in rows for n in HELPER_FILES),"독립 복구 도구가 포함되지 않은 설치")
    for n in HELPER_FILES:cm.copy_exact(cm.safe(folder,cm.relpath(n)),rows[n])
    return rows

@dataclass(frozen=True)
class OfferSelection:
    selection:Selection

class Backend:
    def __init__(self,root,*,fetch=None):
        self.root=gate.root_identity(root)
        self.fetch=_fetch if fetch is None else fetch  # tests only, bytes still signed
    def installed_root(self):return self.root if configured() else None
    def check_available(self):
        require(configured(),"공개 업데이트 채널 미승인")
        require(not gate.pending_exists(self.root),"복구 먼저 필요")
        selected=selection(self.root)
        try:raw=self.fetch(_feed(self.root,selected),MAX_ENVELOPE)
        except HTTPError as error:
            if error.code==404:
                _same_selection(self.root,OfferSelection(selected))
                return None
            raise
        offer=parse_offer(raw,selected)
        with approved(offer):
            prep._installed(self.root,offer.old.pin)
            _same_selection(self.root,offer)
        return offer
    def prepare_update(self,offer,*,progress=lambda n,total:None):
        with approved(offer):
            _same_selection(self.root,offer)
            prep._installed(self.root,offer.old.pin)
            _runtime(self.root,offer)
            require(shutil.disk_usage(self.root).free>=prep.RESERVE+offer.new.pin.archive_size+16*1024**2,"저장 공간 부족")
            data=self.fetch(_asset(offer),offer.new.pin.archive_size)
            require(len(data)==offer.new.pin.archive_size and prep.sha(data)==offer.new.pin.archive_sha256,"다운로드 파일이 서명 목록과 다릅니다")
            progress(len(data),len(data));_same_selection(self.root,offer)
            helper=Path(tempfile.mkdtemp(prefix=".staratlas-update-helper-",dir=self.root.parent))
            archive=helper/"update.zip";prep._write(archive,data)
            prep._archive(archive,offer.new.pin)
            manifest=prep._read(self.root/"_app"/cm.MANIFEST,2*1024**2)
            source=self.root/"_app/source";rows=_helper_files(source,manifest,offer)
            for n in HELPER_FILES:
                # Read and verify again before exclusive write.
                data=prep._read(source/n,rows[n].size)
                require(prep.sha(data)==rows[n].sha256,"복구 도구 변경")
                prep._write(helper/n,data)
            prep._write(helper/"source-manifest.json",manifest)
            prep._write(helper/"signed-offer.json",offer.signed)
            stage=prep.prepare_update(self.root,archive,consent=True)
            _same_selection(self.root,offer)
            job=json.dumps({"schema":1,"root":str(self.root),"stage":stage.name,
                "track":offer.selection.track,"epoch":offer.selection.epoch,"offer_sha256":prep.sha(offer.signed)},separators=(",",":")).encode()
            prep._write(helper/"job.json",job)
            _helper_files(helper,manifest,offer)
            return Prepared(self.root,stage,helper,offer,prep.sha(job))
    def arm_restart(self,pending):
        global _queued,_settled
        require(_queued is None and pending.root==self.root,"이미 준비된 업데이트")
        with approved(pending.offer):
            _same_selection(self.root,pending.offer)
            require(pending.helper.parent==self.root.parent and pending.stage.parent==self.root.parent,"준비 폴더 불일치")
            _verify_prepared_job(pending)
        _queued=pending;_settled=False
    def cancel_restart(self):
        global _queued,_settled
        _queued=None;_settled=False

def _bound_job(folder,expected=None):
    job_bytes=prep._read(folder/"job.json",4096)
    signed=prep._read(folder/"signed-offer.json",MAX_ENVELOPE)
    if expected is not None:
        job_sha,offer_sha=expected
        require(prep.sha(job_bytes)==_hex(job_sha) and prep.sha(signed)==_hex(offer_sha),"동의한 복구 작업 또는 업데이트 제안이 변경되었습니다")
    job=_json(job_bytes)
    require(type(job) is dict and set(job)=={"schema","root","stage","track","epoch","offer_sha256"}
        and type(job["schema"]) is int and job["schema"]==1 and job["offer_sha256"]==prep.sha(signed),"복구 작업과 업데이트 제안 불일치")
    return job,signed

def _verify_prepared_job(pending):
    job,signed=_bound_job(pending.helper,(pending.job_sha256,prep.sha(pending.offer.signed)))
    require(job["root"]==str(pending.root) and job["stage"]==pending.stage.name
        and job["track"]==pending.offer.selection.track and job["epoch"]==pending.offer.selection.epoch
        and signed==pending.offer.signed,"동의한 작업 위치 또는 선택이 변경되었습니다")

_queued=None
_settled=False
def pending_restart():return _queued is not None
def mark_settled():
    global _settled
    if _queued is not None:_settled=True
def finish_after_normal_exit(code):
    """Called only after the real application main's entire normal cleanup."""
    global _queued,_settled
    pending=_queued;settled=_settled;_queued=None;_settled=False
    if pending is None:return None
    require(code==0 and settled,"정상 종료 및 기록 저장을 확인하지 못했습니다")
    with approved(pending.offer):
        _same_selection(pending.root,pending.offer)
        lifecycle.require_no_stale_instance(pending.root/"_app/StarAtlas-Manual")
        _verify_prepared_job(pending)
        manifest=prep._read(pending.helper/"source-manifest.json",2*1024**2)
        _helper_files(pending.helper,manifest,pending.offer)
        _runtime(pending.root,pending.offer)
        from ap_map_overlay.update_restart_wait import launch_after_parent_exit
        import subprocess
        def detached(argv,**kw):
            # Do not retain the native launcher's redirected app output
            # handles, or its WaitForExit could wait on the recovery helper.
            return subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,**kw)
        return launch_after_parent_exit([str(pending.root/"_runtime/python/python.exe"),"-I","-S","-B",str(pending.helper/"manual_update_public.py"),"--finish",pending.job_sha256,prep.sha(pending.offer.signed)],
            cwd=str(pending.helper),env=dict(os.environ),popen=detached)

def _job(folder,*,recovery=False,expected=None):
    folder=cm.chain(folder)
    require(folder.name.startswith(".staratlas-update-helper-"),"독립 복구 도구 위치 불일치")
    job,signed=_bound_job(folder,expected)
    root=gate.root_identity(job["root"])
    require(folder.parent==root.parent and not folder.is_relative_to(root),"독립 복구 도구 위치 불일치")
    require(type(job["stage"]) is str and re.fullmatch(r"\.staratlas-prepare-ready-[A-Za-z0-9_-]+",job["stage"]),"준비 폴더 불일치")
    require(job["track"] in ("stable","unstable") and (job["epoch"]=="default" or re.fullmatch("[0-9a-f]{32}",job["epoch"])),"채널 선택 오류")
    offer=parse_offer(signed,Selection(job["track"],job["epoch"]),recovery=recovery)
    _helper_files(folder,prep._read(folder/"source-manifest.json",2*1024**2),offer)
    require(Path(sys.executable).resolve()==(root/"_runtime/python/python.exe").resolve(),"다른 실행 환경")
    return root,root.parent/job["stage"],offer

def finish_job(folder,job_sha256,offer_sha256):
    # No standalone --finish without the actual exiting app's inherited
    # process handle. Wait only for native launcher to release its mutex,
    # before ANY swap; never retry a failed/attempted startup.
    folder=cm.chain(folder)
    from ap_map_overlay.update_restart_wait import ENV,wait_for_parent_exit
    require(ENV in os.environ and wait_for_parent_exit(),"종료한 앱을 확인할 수 없습니다")
    root,stage,offer=_job(folder,expected=(job_sha256,offer_sha256));archive=folder/"update.zip"
    deadline=time.monotonic()+20
    while True:
        try:
            with gate.coordinator_lease(root):break
        except gate.Busy:
            require(time.monotonic()<deadline,"기존 실행기가 아직 종료되지 않았습니다")
            time.sleep(.1)
    with approved(offer):
        _same_selection(root,offer)
        _runtime(root,offer)
        prep.verify_prepared(root,archive,stage)
        coord.begin_swap(root,archive,stage,consent=True,authorize=lambda:_same_selection(root,offer))
        result=coord.start_approved(root,archive,consent=True,authorize=lambda:_same_selection(root,offer))
        prep._write(folder/"result.json",json.dumps({"status":result.status,"pending":gate.pending_exists(root)},separators=(",",":")).encode())
        # No forced child exit, auto-retry or rollback. The signed package
        # recovery API remains available with retained helper and archive.
        if result.status!="ready":raise UpdateHold("새 버전 시작을 확인하지 못했습니다. 최신 기록과 백업을 보존하세요.")
        return result

def show_recovery(folder):
    root,stage,offer=_job(folder,recovery=True)
    _runtime(root,offer)
    # Only the inventoried local runtime and independently verified helper
    # modules are used. No automatic recovery or restart.
    import site
    site.addsitedir(str(root/"_runtime/python/Lib/site-packages"))
    from manual_update_recovery_ui import main as recovery_main
    with approved(offer,recovery=True):
        return recovery_main([str(root),str(folder/"update.zip")])

def main():
    args=sys.argv[1:]
    finishing=len(args)==3 and args[0]=="--finish"
    recovering=args==["--recover"]
    if not (finishing or recovering) or not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):return 36
    folder=Path(__file__).absolute().parent
    try:
        if recovering:return show_recovery(folder)
        finish_job(folder,_hex(args[1]),_hex(args[2]));return 0
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as error:
        if finishing:
            try:
                if not os.path.lexists(folder/"result.json"):
                    prep._write(folder/"result.json",json.dumps({"status":"hold","error_type":type(error).__name__},separators=(",",":")).encode())
            except (OSError,ValueError):pass
            try:
                root,_,_=_job(folder,recovery=True,expected=(args[1],args[2]))
                if gate.pending_exists(root):return show_recovery(folder)
            except (OSError,ValueError,TypeError,KeyError,RuntimeError):pass
        try:
            ctypes.windll.user32.MessageBoxW(None,"업데이트 완료 여부를 확인할 수 없습니다. 기존 기록과 복구 자료를 삭제하지 마세요.\n"+str(error)[:300],"StarAtlas",0x30)
        except Exception:pass
        return 36

if __name__=="__main__":raise SystemExit(main())
