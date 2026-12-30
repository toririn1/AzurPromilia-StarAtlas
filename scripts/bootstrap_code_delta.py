"""Offline bridge for old full-only clients. Never launches or migrates data."""
import argparse,ctypes,sys,hashlib
from contextlib import contextmanager
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ap_map_overlay import portable_activation as a,portable_delta as d,release_channel as c

@contextmanager
def closed_app_guard():
    # Same existing desktop instance marker. Never terminate another process.
    if sys.platform!="win32":raise ValueError("Windows only")
    from ctypes import wintypes
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR];k.CreateMutexW.restype=wintypes.HANDLE
    k.CloseHandle.argtypes=[wintypes.HANDLE];k.CloseHandle.restype=wintypes.BOOL
    ctypes.set_last_error(0)
    h=k.CreateMutexW(None,False,"Local\\APStarAtlasOverlay_SingleInstance_v1");err=ctypes.get_last_error()
    if not h:raise ValueError("cannot verify application closure")
    try:
        if err==183:raise ValueError("close StarAtlas normally first")
        yield
    finally:k.CloseHandle(h)

def bootstrap(root,archive,descriptor,descriptor_sha256,*,guard=closed_app_guard):
    root=d._chain(root);descriptor=Path(descriptor);d._safe(descriptor)
    with descriptor.open("rb") as f:raw=f.read(32769)
    if len(raw)>32768 or hashlib.sha256(raw).hexdigest()!=descriptor_sha256:raise ValueError("descriptor verification failed")
    doc=d._json_bytes(raw)
    with guard():
        old=a.read_pointer(root)
        release=c.parse_descriptor(doc,c._asset_url(doc["tag"],doc["archive_name"]),current_tag=old.current.tag)
        if release.format!="delta":raise ValueError("delta required")
        target=a.Version(release.tag,release.exe_sha256)
        _,_,base=d.verified_base(root,release)
        dest=root/"staratlas-versions"/release.tag
        if dest.exists():d.verify_target(dest,release,base)
        else:d.stage_delta(archive,root,release)
        # Only a pointer transaction. The previous version and root launcher stay intact.
        return a.activate_after_clean_exit(root,expected_current=old.current,target=target,clean_exit=True,
             verify_stage=lambda path,v:bool(d.verify_target(path,release,base)),launch=lambda path:None)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--archive",type=Path,required=True);p.add_argument("--descriptor",type=Path,required=True);p.add_argument("--descriptor-sha256",required=True);args=p.parse_args()
    if not bootstrap(args.root,args.archive,args.descriptor,args.descriptor_sha256):raise SystemExit(1)
    print("Ready. Open your existing StarAtlas launcher.")
if __name__=="__main__":main()
