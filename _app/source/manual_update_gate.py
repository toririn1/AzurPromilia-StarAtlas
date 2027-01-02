"""Manual portable writer lease. No official updater behavior or process kill."""
from contextlib import contextmanager
from pathlib import Path
import ctypes, hashlib, os, stat
from ctypes import wintypes

PENDING=".staratlas-update-pending"
WRITER_PREFIX="Local\\StarAtlasManualWriter-v1-"
NATIVE_PREFIX="Local\\StarAtlasSourcePortable-"
class Busy(ValueError):pass
def require(v,msg):
    if not v:raise Busy(msg)
def plain_chain(path):
    p=Path(os.path.abspath(path))
    for q in reversed((p,*p.parents)):
        try:s=q.lstat()
        except FileNotFoundError:continue
        require(not stat.S_ISLNK(s.st_mode) and not getattr(s,"st_file_attributes",0)&0x400,"Linked root refused")
    return p
def root_identity(root):
    raw=Path(root)
    require(os.name=="nt" and len(raw.drive)==2 and raw.drive[0].isalpha() and raw.drive[1]==":"
            and raw.is_absolute() and ".." not in raw.parts,"Local Windows folder required")
    p=plain_chain(root)
    require(p.is_dir(),"Root missing")
    require(p!=p.parent,"Local Windows folder required")
    drive_type=ctypes.WinDLL("kernel32",use_last_error=True).GetDriveTypeW
    drive_type.argtypes=(wintypes.LPCWSTR,);drive_type.restype=wintypes.UINT
    require(drive_type(p.anchor) in (2,3),"Local Windows drive required")
    resolved=p.resolve(strict=True)
    # Reject short names, substituted drives and other aliases when their
    # spelling is not the same as the resolved path. Never equate Python's
    # expanding Unicode upper() with the launcher's .NET invariant casing.
    require(_invariant_upper(str(p))==_invariant_upper(str(resolved)),
            "Native mutex root identity not proven")
    return resolved
def _hash(text):return hashlib.sha256(text.encode("utf8")).hexdigest()
def _invariant_upper(text):
    """Windows invariant NLS uppercase, matching .NET Framework ToUpperInvariant.

    Use UTF-16 lengths, including for supplementary characters. Reject failed
    conversion rather than falling back to a different mutex identity.
    """
    require(os.name=="nt" and bool(text) and "\0" not in text,"Invalid root text")
    units=len(text.encode("utf-16-le"))//2
    fn=ctypes.WinDLL("kernel32",use_last_error=True).LCMapStringEx
    fn.argtypes=(wintypes.LPCWSTR,wintypes.DWORD,wintypes.LPCWSTR,ctypes.c_int,
                 ctypes.c_void_p,ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_longlong)
    fn.restype=ctypes.c_int
    count=fn("",0x200,text,units,None,0,None,None,0)  # LCMAP_UPPERCASE
    require(count>0,"Invariant casing unavailable")
    buf=ctypes.create_unicode_buffer(count)
    written=fn("",0x200,text,units,buf,count,None,None,0)
    require(written==count,"Invariant casing failed")
    return ctypes.string_at(ctypes.addressof(buf),written*2).decode("utf-16-le")
def writer_name(root):return WRITER_PREFIX+_hash(_invariant_upper(str(root_identity(root))))
def native_name(root):
    return NATIVE_PREFIX+_hash(_invariant_upper(str(root_identity(root))))
def pending_exists(root):
    p=root/PENDING
    # A malformed marker/link is also a block, not an absent marker.
    return os.path.lexists(p)
def _kernel():
    require(os.name=="nt","Windows only")
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR);k.CreateMutexW.restype=wintypes.HANDLE
    k.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD);k.WaitForSingleObject.restype=wintypes.DWORD
    k.ReleaseMutex.argtypes=(wintypes.HANDLE,);k.ReleaseMutex.restype=wintypes.BOOL
    k.CloseHandle.argtypes=(wintypes.HANDLE,);k.CloseHandle.restype=wintypes.BOOL
    return k
def _exclusive_handle(name):
    # Existence lease, not thread ownership: survives until the OS closes
    # all handles, including a process with background writers still exiting.
    k=_kernel();ctypes.set_last_error(0);h=k.CreateMutexW(None,False,name);err=ctypes.get_last_error()
    require(bool(h),"Writer lease unavailable")
    if err==183:
        k.CloseHandle(h);raise Busy("Writer still running or coordinator active")
    return k,h
@contextmanager
def writer_lease(root):
    """For small test harnesses and the external coordinator, not app lifetime."""
    k,h=_exclusive_handle(writer_name(root))
    try:yield
    finally:k.CloseHandle(h)
_APP_HANDLES=[]
def hold_app_lifetime(source):
    """Guard normal manual app entry before any main() state writes.

    No explicit release: OS closes lease on actual process termination.
    No support for repeated main() invocation in one process.
    """
    source=plain_chain(source)
    # Only portable manual profile; ordinary frozen/source dev behavior unchanged.
    if not (source/"scripts/manual_resource_pins.json").is_file():return
    require(source.name=="StarAtlas-Manual" and source.parent.name=="_app","Use the prepared portable installation")
    hold_root_lifetime(source.parent.parent)

def hold_setup_lifetime(source):
    source=plain_chain(source)
    require(source.name=="source" and source.parent.name=="_app","Use the portable source directory")
    hold_root_lifetime(source.parent.parent)

def hold_root_lifetime(root):
    root=root_identity(root)
    require(not pending_exists(root),"Update recovery pending")
    k,h=_exclusive_handle(writer_name(root))
    if pending_exists(root):
        k.CloseHandle(h);raise Busy("Update recovery pending")
    _APP_HANDLES.append((k,h))
@contextmanager
def coordinator_lease(root):
    """Native parent mutex THEN writer existence lease, nonblocking.

    This is only a quiescence proof for a release whose ALL supported state
    entrypoints use the writer guard. It is not proof for unmodified R3.
    """
    k=_kernel();h=k.CreateMutexW(None,False,native_name(root))
    require(bool(h),"Native lease unavailable")
    owned=False
    try:
        result=k.WaitForSingleObject(h,0)
        require(result in (0,0x80),"Close StarAtlas normally before update")
        owned=True
        with writer_lease(root):yield
    finally:
        if owned:k.ReleaseMutex(h)
        k.CloseHandle(h)
