"""Fixed installed startup script. Invoked only by a reviewed external helper."""
from pathlib import Path
import os,sys

def _private_stdout():
    """Reserve the owned pipe; redirect Python, CRT and Win32 stdout."""
    import ctypes,msvcrt
    from ctypes import wintypes
    sys.stdout.flush()
    private=os.fdopen(os.dup(sys.stdout.fileno()),"wb",buffering=0)
    os.set_inheritable(private.fileno(),False)
    try:
        with open(os.devnull,"wb") as sink:
            os.dup2(sink.fileno(),1,inheritable=False)
        k=ctypes.WinDLL("kernel32",use_last_error=True)
        k.SetStdHandle.argtypes=(wintypes.DWORD,wintypes.HANDLE);k.SetStdHandle.restype=wintypes.BOOL
        if not k.SetStdHandle(-11,msvcrt.get_osfhandle(1)):
            raise OSError("Could not isolate readiness pipe")
        return private
    except BaseException:
        private.close();raise

def _enter_after_admission(source,packages,*,offline_map=False):
    """Internal continuation. The entry module must already own admission."""
    import manual_update_entry as entry
    import manual_update_gate as gate
    gate.require(entry.ready_pending(),"No private admission")
    # Only AFTER admission, activate the independently inventoried runtime's
    # own site-packages. pywin32 requires its pinned local .pth bootstrap.
    packages=gate.plain_chain(packages)
    if not packages.is_dir():return 36
    import site
    before={Path(p).resolve() for p in sys.path if p}
    site.addsitedir(str(packages))
    if not all(p and (Path(p).resolve() in before or Path(p).resolve().is_relative_to(packages.resolve())) for p in sys.path):
        return 36
    os.environ.pop("AP_MANUAL_READY_CHALLENGE",None)
    os.environ.update(AP_DISABLE_UPDATE_CHECK="1",AP_DISABLE_WORKSHOP="1",AP_DISABLE_RELEASE_NOTES="1")
    from manual_runtime import diagnose
    if not diagnose()["ok"]:return 36
    from run_overlay import main as app_main
    return app_main(["--no-vision-loop"] if offline_map else [])

def main():
    if sys.argv[1:] not in ([],["--offline-map"]):return 36
    offline_map=sys.argv[1:]==["--offline-map"]
    source=Path(__file__).absolute().parent
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):return 36
    if source.name!="StarAtlas-Manual" or source.parent.name!="_app":return 36
    runtime=source.parent.parent/"_runtime/python"
    private=None
    try:
        if Path(sys.executable).resolve(strict=True)!=(runtime/"python.exe").resolve(strict=True):return 36
        if Path(sys.prefix).resolve(strict=True)!=runtime.resolve(strict=True):return 36
        if not all(p and Path(p).resolve().is_relative_to(runtime.resolve()) for p in sys.path):return 36
        # Only stdlib and verified source helpers before admission.
        sys.path.insert(0,str(source))
        import manual_update_entry as entry
        import manual_update_gate as gate
        gate.plain_chain(runtime)
        private=_private_stdout()
        entry.admit(source,sys.stdin.buffer,private)
        # No ordinary app code should accidentally read the private pipe.
        sys.stdin.close()
        return _enter_after_admission(source,runtime/"Lib/site-packages",offline_map=offline_map)
    except (OSError,ValueError,RuntimeError,ImportError) as error:
        print("Manual startup refused: "+str(error),file=sys.stderr)
        return 36
    finally:
        if private is not None and not private.closed:private.close()

if __name__=="__main__":raise SystemExit(main())
