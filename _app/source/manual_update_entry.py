"""Process-private manual admission context, never an environment bypass."""
from pathlib import Path
import time,socket,threading,http.client
import manual_update_gate as gate
_reserved=None
_entered=False
_ready=None

def _manual(source):
    source=Path(source)
    # A partially missing source marker cannot turn an installed portable
    # launch into an unrestricted developer launch during a swap.
    return ((source/"scripts/manual_resource_pins.json").is_file()
        or (source.parent.name.casefold()=="_app" and source.name.casefold() in ("source","staratlas-manual")))

def reserve(source):
    global _reserved
    if not _manual(source):return
    source=gate.plain_chain(source)
    gate.require(source.name=="StarAtlas-Manual" and source.parent.name=="_app","Use the installed source")
    gate.require((source/"scripts/manual_resource_pins.json").is_file(),"Manual source marker missing")
    if _reserved is None:
        gate.hold_app_lifetime(source)
        _reserved=source
    gate.require(_reserved==source and not _entered,"Manual entry already used or different root")

def claim(source):
    global _entered
    if not _manual(source):return
    source=gate.plain_chain(source)
    reserve(source)
    _entered=True

def admit(source,pipe,ready_stream):
    """Only a successful actual child_admit establishes an admission."""
    global _reserved,_ready
    gate.require(_reserved is None and not _entered and _ready is None,"Manual entry already used")
    from manual_update_admission import child_admit
    source=gate.plain_chain(source)
    gate.require((source/"scripts/manual_resource_pins.json").is_file(),"Manual source marker missing")
    token=child_admit(source,pipe)
    _reserved=source
    _ready=(source,token,ready_stream)

def ready_pending():
    return _ready is not None

def schedule_ready(hub,server,thread,listener,*,schedule):
    """Only admitted live UI + exact local listener + actual HTTP success.

    One bounded asynchronous read-only GET / probe (no proxy/redirects).
    The loop is limited to this admission attempt, never normal startup.
    """
    if not ready_pending() or not _entered:return
    deadline=time.monotonic()+20.0
    probe_done=threading.Event()
    probe_ok=[False]
    probe_started=False
    def probe(port):
        conn=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
        try:
            conn.request("GET","/",headers={"Connection":"close"})
            res=conn.getresponse()
            probe_ok[0]=res.status==200 and res.headers.get("Content-Type","").split(";",1)[0]=="text/html" and bool(res.read(1))
        except (OSError,http.client.HTTPException):pass
        finally:conn.close();probe_done.set()
    def check():
        global _ready
        nonlocal probe_started
        if _ready is None:return
        source,token,stream=_ready
        try:
            healthy=(hub is not None and hub.isVisible() and thread is not None
                and thread.is_alive() and server.started and not server.should_exit
                and listener.getsockname()[0]=="127.0.0.1"
                and bool(listener.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)))
        except (OSError,RuntimeError,AttributeError):healthy=False
        if healthy and not probe_started:
            probe_started=True
            threading.Thread(target=probe,args=(listener.getsockname()[1],),name="manual-local-ready",daemon=True).start()
        if healthy and probe_done.is_set() and probe_ok[0] and time.monotonic()<deadline:
            _ready=None
            from manual_update_lifecycle import frame
            try:stream.write(frame(token,source/"clean-source-manifest.json"));stream.flush()
            except (OSError,ValueError):pass
            finally:stream.close()
        elif time.monotonic()<deadline and not (probe_done.is_set() and not probe_ok[0]):
            schedule(100,check)
        else:
            _ready=None
            stream.close()
    schedule(0,check)
