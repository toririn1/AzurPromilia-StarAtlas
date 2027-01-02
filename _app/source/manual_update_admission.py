"""Private child admission trial. Trusted local coordinator only.

No public executable/CLI, no arbitrary selected command. The product caller
must obtain its launch specification from independently reviewed package and
runtime identities. The current product activation registry is empty.
This is not a sandbox against malicious code running as the same Windows user.
"""
from dataclasses import dataclass
from pathlib import Path
import ctypes,hashlib,json,os,re,secrets,subprocess
from ctypes import wintypes
import clean_manual as cm
import manual_update_gate as gate
import manual_update_lifecycle as lifecycle

INTENT="startup-intent.json"
GRANT="startup-grant.json"
CONSUMED="startup-consumed.json"
ABORT="startup-abort.json"
READY="startup-ready-observed.json"
MAX_RECORD=4096
class AdmissionHold(ValueError):pass
def require(v,msg):
    if not v:raise AdmissionHold(msg)
def digest(b):return hashlib.sha256(b).hexdigest()
def _sha_file(p,cap):
    p=cm.chain(p)
    require(p.is_file() and cm.plain(p),"Unknown executable/source")
    with p.open("rb") as f:data=f.read(cap+1)
    require(len(data)<=cap,"File exceeds reviewed bound")
    return digest(data)
def _hex(s,n):
    require(type(s) is str and re.fullmatch("[0-9a-f]{"+str(n)+"}",s),"Invalid identity")
    return s
def _read(p):
    p=cm.chain(p);require(p.is_file() and cm.plain(p),"Missing admission record")
    with p.open("rb") as f:b=f.read(MAX_RECORD+1)
    require(len(b)<=MAX_RECORD,"Admission record too large")
    def pairs(values):
        obj={}
        for k,v in values:
            require(k not in obj,"Duplicate record field");obj[k]=v
        return obj
    return json.loads(b,object_pairs_hook=pairs)
def _write(p,obj):
    b=json.dumps(obj,sort_keys=True,separators=(",",":")).encode("ascii")
    require(len(b)<=MAX_RECORD,"Admission record too large")
    cm.chain(p)
    with p.open("xb") as f:f.write(b);f.flush();os.fsync(f.fileno())
def _pending(root):
    p=cm.chain(root/gate.PENDING)
    require(p.is_dir(),"Recovery barrier missing")
    return p
def _journal_id(pending,transaction):
    p=cm.chain(pending/"journal.json")
    require(p.is_file() and cm.plain(p),"Swap journal unavailable")
    with p.open("rb") as f:raw=f.read(2*1024**2+1)
    require(len(raw)<=2*1024**2,"Swap journal limit")
    j=json.loads(raw)
    require(type(j) is dict and j.get("schema")=="staratlas-manual-swap-v2" and j.get("phase")=="swapped" and j.get("id")==transaction,"Swap not confirmed")

def rollback_fenced(root):
    p=root/gate.PENDING
    return any(os.path.lexists(p/n) for n in (INTENT,GRANT,CONSUMED,ABORT,READY))

def _open_writer(root):
    """Open the exact already-existing writer object, never create a new one.

    Parent holds its handle through the READY observation. The child takes
    a separate handle to the same named kernel object before consuming the
    grant. This uses documented OpenMutexW, not unavailable handle comparison.
    """
    k=gate._kernel()
    k.OpenMutexW.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR)
    k.OpenMutexW.restype=wintypes.HANDLE
    h=k.OpenMutexW(0x00100000,False,gate.writer_name(root))  # SYNCHRONIZE
    require(bool(h),"Coordinator writer lease unavailable")
    return k,h

def child_admit(source,pipe):
    """Before app imports/state writes; one-use grant on inherited private pipe.

    There is no environment-token or ordinary main fallback. A private
    challenge and the actual executing child identity bind the grant.
    """
    source=cm.chain(source)
    require(source.name=="StarAtlas-Manual" and source.parent.name=="_app","Unknown installed source")
    root=gate.root_identity(source.parent.parent);pending=_pending(root)
    line=pipe.readline(66)
    require(type(line) is bytes and len(line)==65 and line[-1:]==b"\n","Private admission frame missing")
    try:token=_hex(line[:-1].decode("ascii"),64)
    except UnicodeError:raise AdmissionHold("Invalid admission frame") from None
    intent=_read(pending/INTENT);grant=_read(pending/GRANT)
    require(type(intent) is dict and set(intent)=={"schema","transaction","manifest","commitment"} and intent["schema"]=="manual-admission-v1","Unknown admission intent")
    _hex(intent["transaction"],32);_hex(intent["manifest"],64)
    _journal_id(pending,intent["transaction"])
    require(intent["commitment"]==digest(token.encode("ascii")),"Private challenge mismatch")
    require(grant=={**intent,"pid":os.getpid()},"Grant is not for this executing child")
    require(_sha_file(source/cm.MANIFEST,2*1024**2)==intent["manifest"],"Installed manifest mismatch")
    require(not os.path.lexists(pending/ABORT),"Admission aborted")
    # Acquire the same kernel object while the coordinator holds its lease.
    k,handle=_open_writer(root)
    accepted=False
    try:
        require(not os.path.lexists(pending/CONSUMED),"Admission already consumed")
        require(not os.path.lexists(pending/ABORT),"Admission aborted")
        (pending/GRANT).rename(pending/CONSUMED)
        require(_read(pending/CONSUMED)==grant,"Consumed grant changed")
        require(not os.path.lexists(pending/ABORT),"Admission aborted")
        gate._APP_HANDLES.append((k,handle))
        accepted=True
        return token
    finally:
        if not accepted:k.CloseHandle(handle)

@dataclass(frozen=True)
class TrialSpec:
    # Internal data supplied only by a trusted caller, not a user descriptor.
    interpreter:Path
    interpreter_sha256:str
    bootstrap:Path
    bootstrap_sha256:str
    manifest_sha256:str
    offline_map:bool=False

@dataclass
class TrialResult:
    status:str
    process:object=None
    detail:str=""

def _archive_ready(pending,archive):
    pending.rename(archive)

def _trial(root,spec,transaction,*,timeout=5.0):
    """Private fixture-tested core, no public guarded-release caller yet."""
    root=gate.root_identity(root)
    with gate.coordinator_lease(root):
        return _trial_locked(root,spec,transaction,timeout=timeout)

def _trial_locked(root,spec,transaction,*,timeout=5.0):
    """Internal verified-child protocol. Caller holds both coordinator leases.

    Intent survives all failures. Return the owned process on failure, never
    kill or launch another. No rollback after intent publication, even before
    a child writes. Only the exact live READY may archive the barrier.
    """
    root=gate.root_identity(root);pending=_pending(root)
    _hex(transaction,32);_hex(spec.manifest_sha256,64)
    _journal_id(pending,transaction)
    require(not rollback_fenced(root),"Admission already attempted")
    require(_sha_file(spec.interpreter,32*1024**2)==spec.interpreter_sha256,"Interpreter pin mismatch")
    require(_sha_file(spec.bootstrap,128*1024)==spec.bootstrap_sha256,"Bootstrap pin mismatch")
    installed=root/"_app/StarAtlas-Manual"
    require(_sha_file(installed/cm.MANIFEST,2*1024**2)==spec.manifest_sha256,"Target manifest mismatch")
    require(cm.chain(spec.bootstrap).parent==cm.chain(installed),"Bootstrap outside installed source")
    require(type(spec.offline_map) is bool,"Invalid offline option")
    token=secrets.token_hex(32)
    intent={"schema":"manual-admission-v1","transaction":transaction,"manifest":spec.manifest_sha256,"commitment":digest(token.encode("ascii"))}
    _write(pending/INTENT,intent)  # durable fence BEFORE process start
    p=None;sent=False
    try:
        env=dict(os.environ)
        env.pop(lifecycle.ENV,None)
        # Only the pipe contains the challenge. No inherited user-controlled
        # numeric handle, secret command argument, or environment bypass.
        args=[str(spec.interpreter),"-I","-S","-B",str(spec.bootstrap)]
        if spec.offline_map:args.append("--offline-map")
        p=subprocess.Popen(args,cwd=installed,
            env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            close_fds=True)
        grant={**intent,"pid":p.pid}
        _write(pending/GRANT,grant)
        p.stdin.write(token.encode("ascii")+b"\n");p.stdin.flush();sent=True
        lifecycle.await_ready(p,token,spec.manifest_sha256,timeout=timeout)
        require(_read(pending/CONSUMED)==grant and not os.path.lexists(pending/GRANT),"One-use consumption not confirmed")
        require(p.poll() is None and not os.path.lexists(pending/ABORT),"Child exited or admission aborted")
        # No snapshot comparison after child begins writing: keep ALL current
        # data, archive original backup and admission evidence without deletion.
        archive=root/(".staratlas-update-accepted-"+transaction)
        require(not os.path.lexists(archive),"Recovery archive already exists")
        require(_read(pending/INTENT)==intent,"Intent changed")
        # Durable observation, not a recoverable launch permission. If the
        # helper dies before archival, later inspectors must NOT clear pending.
        _write(pending/READY,{**grant,"schema":"manual-ready-observed-v1"})
        require(p.poll() is None,"Child exited after READY")
        _archive_ready(pending,archive)
        return TrialResult("ready",p)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as e:
        # If a child is waiting before the grant, EOF is a natural refusal.
        # After sending, leave the owned live process/pipe to the caller.
        try:_write(pending/ABORT,{"schema":"manual-admission-abort-v1","transaction":transaction})
        except (OSError,ValueError):pass  # intent still fences rollback
        if p is not None and not sent and p.stdin is not None:
            try:p.stdin.close()
            except OSError:pass
        return TrialResult("hold",p,str(e))
