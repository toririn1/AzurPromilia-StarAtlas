"""Manual portable lifecycle primitives; no activation or pending bypass.

A future trusted external coordinator owns the exact launched child and its
private output pipe. Readiness is evidence, not authority to start a process
or remove a recovery barrier. No file-based ready receipt, PID lookup, kill,
or automatic rollback.
"""
from pathlib import Path
import hashlib,json,os,re,queue,threading
import clean_manual as cm

ENV="AP_MANUAL_READY_CHALLENGE"
PREFIX=b"STARATLAS-MANUAL-READY-V1 "
MAX_FRAME=1024
class LifecycleHold(ValueError):pass
def require(v,msg):
    if not v:raise LifecycleHold(msg)
def _challenge(token):
    require(isinstance(token,str) and re.fullmatch(r"[0-9a-f]{64}",token) is not None,"Invalid private challenge")
    return token
def _digest(digest):
    require(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest) is not None,"Invalid manifest digest")
    return digest

def settle_normal_exit(engine,gps,db,server_thread,overlay,close_logs):
    """Called only after the existing normal Qt quit/cleanup path.

    Stop writers before a strict final progress save. Do not force GPS cursor,
    close editors, or terminate a process. Failed settlement is not clean exit.
    """
    require(engine.stop(wait=True) is True,"Capture writer did not stop")
    require(server_thread is None or not server_thread.is_alive(),"Server writer did not stop")
    worker=getattr(overlay,"_thread",None)
    require(worker is None or not worker.is_alive(),"Overlay writer did not stop")
    require(gps.restart_ready() is True,"Route is not durably settled")
    with db._lock:
        db._save_progress_unlocked(strict=True)
    require(close_logs() is True,"Log writer did not stop")

def require_no_stale_instance(installed):
    # No deletion based on PID reuse or mere lock absence.
    require(not os.path.lexists(installed/"state/active_instance.json"),"Previous exit unconfirmed; retain instance evidence")

def frame(token,manifest):
    """Produce a bounded receipt for this process, not a reusable file."""
    token=_challenge(token)
    p=cm.chain(manifest)
    require(p.is_file() and cm.plain(p) and p.stat().st_size<=2*1024**2,"Manifest unavailable")
    with p.open("rb") as f:data=f.read(2*1024**2+1)
    require(len(data)<=2*1024**2,"Manifest limit")
    return PREFIX+json.dumps({"challenge":token,"manifest":hashlib.sha256(data).hexdigest(),"pid":os.getpid()},separators=(",",":"),sort_keys=True).encode("ascii")+b"\n"

def report_ready(source,stream):
    """One-shot emission at an existing UI readiness callback.

    No pending marker exemption. Without an explicit challenge nothing is
    emitted. A broken pipe does not authorize activation or block the UI.
    """
    token=os.environ.pop(ENV,"")
    if not token:return False
    try:
        data=frame(token,source/cm.MANIFEST)
        stream.write(data);stream.flush()
        return True
    except (OSError,ValueError,AttributeError,TypeError):return False

def await_ready(process,token,expected_manifest,*,timeout=5.0):
    """Observe the exact Popen child with its dedicated binary stdout pipe.

    Caller MUST launch the trusted, verified child itself; this function does
    not prove package approval or grant a pending exemption. Timeout/EOF/
    mismatch means HOLD. Never terminate or wait indefinitely for the child.
    """
    import subprocess
    require(isinstance(process,subprocess.Popen) and process.stdout is not None,"Owned child pipe required")
    token=_challenge(token);digest=_digest(expected_manifest)
    require(type(timeout) in (int,float) and 0<timeout<=30,"Readiness timeout limit")
    require(process.poll() is None,"Child already exited")
    require(not getattr(process,"_manual_ready_read_started",False),"Readiness is one-shot; do not retry")
    process._manual_ready_read_started=True
    q=queue.Queue(maxsize=1)
    def read():
        try:q.put(process.stdout.readline(MAX_FRAME+1))
        except (OSError,ValueError) as e:q.put(e)
    # A single outstanding read; after timeout the caller must keep the child
    # and its pipe alive, not retry or start a second child. No kill.
    reader=threading.Thread(target=read,name="manual-ready-receipt",daemon=True)
    reader.start()
    try:line=q.get(timeout=timeout)
    except queue.Empty:raise LifecycleHold("Readiness not confirmed; leave child/recovery untouched") from None
    require(type(line) is bytes and len(line)<=MAX_FRAME and line.startswith(PREFIX) and line.endswith(b"\n"),"Missing or invalid readiness frame")
    try:obj=json.loads(line[len(PREFIX):].decode("ascii"))
    except (ValueError,UnicodeError):raise LifecycleHold("Malformed readiness frame") from None
    require(type(obj) is dict and set(obj)=={"challenge","manifest","pid"} and obj["challenge"]==token and obj["manifest"]==digest and type(obj["pid"]) is int and obj["pid"]==process.pid,"Readiness identity mismatch")
    require(process.poll() is None,"Child exited before readiness was observed")
    return True

def wait_clean_exit(process,*,timeout=5.0):
    """Wait on an owned process handle; no kill, no PID-based inference."""
    import subprocess
    require(isinstance(process,subprocess.Popen),"Owned child required")
    require(type(timeout) in (int,float) and 0<timeout<=30,"Exit timeout limit")
    try:code=process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:raise LifecycleHold("Normal exit not confirmed; do not switch") from None
    require(code==0,"Child reported failed exit")
    return True
