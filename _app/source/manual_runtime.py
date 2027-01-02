"""Dependency diagnostic and GUI entry for the manual source profile."""
import argparse,importlib,importlib.metadata,json,os,re,struct,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
CRITICAL=("PyQt6.QtCore","PyQt6.QtWidgets","numpy","cv2","PIL.Image","fastapi","uvicorn","win32api")
def diagnose(*,info=None,bits=None,lookup=None,load=None):
    info=sys.version_info if info is None else info
    bits=struct.calcsize("P")*8 if bits is None else bits
    lookup=importlib.metadata.version if lookup is None else lookup
    load=importlib.import_module if load is None else load
    issues=[]
    if tuple(info[:2])!=(3,12) or bits!=64:
        issues.append("Python 3.12 x64 required (found %s / %s-bit)"%(".".join(map(str,info[:3])),bits))
    else:
        for line in (ROOT/"requirements-windows-py312.lock.txt").read_text("utf8").splitlines():
            if not line.strip() or line.startswith("#"):continue
            m=re.fullmatch(r"([\w.-]+)==([^ ]+) --hash=sha256:[0-9a-f]{64}",line)
            if not m:issues.append("Invalid dependency lock line");continue
            name,version=m.groups()
            try:actual=lookup(name)
            except importlib.metadata.PackageNotFoundError:issues.append(name+" "+version+" missing");continue
            if actual!=version:issues.append(name+" expected "+version+", found "+actual)
        if not issues:
            os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
            for name in CRITICAL:
                try:load(name)
                except (ImportError,OSError,RuntimeError) as error:issues.append(name+" load failed: "+str(error)[:200])
    return {"ok":not issues,"runtime":".".join(map(str,info[:3]))+" x"+str(bits),"issues":issues,
            "check":"installed versions and critical imports; not a wheel provenance check"}
def main(argv=None):
    # Isolated (-I) launch omits the script directory. Resolve only this installed source root.
    sys.path.insert(0,str(ROOT))
    p=argparse.ArgumentParser();p.add_argument("action",choices=("probe","setup","run","run-offline"));a=p.parse_args(argv)
    if a.action!="probe" and ROOT.parent.name=="_app":
        from manual_update_gate import pending_exists
        if pending_exists(ROOT.parent.parent):return 32
    result=diagnose()
    if a.action=="probe":
        print(json.dumps(result,ensure_ascii=True));return 0 if result["ok"] else 20
    if not result["ok"]:
        if os.name=="nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,"실행 환경을 확인해 주세요.\n"+"\n".join(result["issues"]),"StarAtlas",0x10)
        return 20
    from clean_manual import main as start
    return start([] if a.action=="setup" else ["run","--offline-map"] if a.action=="run-offline" else ["run"])
if __name__=="__main__":raise SystemExit(main())
