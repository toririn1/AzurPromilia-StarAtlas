"""Read-only frozen resource preflight, before state, capture or single-instance activation.

A full build manifest describes the completed local install, not the partial
starter archive. No resource acquisition, repair, state lookup or network.
"""
from __future__ import annotations
import hashlib,json,re,sys
from pathlib import Path

MAX_MANIFEST=8*1024*1024
MAX_TOTAL=512*1024*1024
NOTICE="지도 자료가 없거나 손상되었습니다. 설치 폴더의 StarAtlas.exe로 지도 준비를 다시 확인해 주세요. 진행 기록은 변경하지 않았습니다."
PREFIXES=("raw_apbm/","native_atlas/","ap_map_overlay/static/")

def plain(p):
    return not p.is_symlink() and not p.is_junction()

def safe_file(root,relative):
    if not isinstance(relative,str) or not relative or len(relative)>512:
        raise ValueError("invalid resource path")
    parts=relative.split("/")
    if any(not p or p in (".","..") or p.endswith(("."," ")) or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",p,re.I) or any(ord(c)<32 or c in '\\:<>"|?*' for c in p) for p in parts):
        raise ValueError("unsafe resource path")
    current=root
    for part in parts:
        current=current/part
        if not plain(current):raise ValueError("linked resource path")
    if not current.is_file() or not current.resolve().is_relative_to(root.resolve()):
        raise ValueError("missing resource")
    return current

def verify_resources(version,internal):
    """Exact size and SHA for each declared resource; never reads state."""
    version,internal=Path(version),Path(internal)
    if not version.is_dir() or not plain(version) or not internal.is_dir() or not plain(internal) or internal.resolve()!=version.resolve()/"_internal":
        raise ValueError("invalid resource directory")
    mf=safe_file(version,"BUILD_PROVENANCE.json")
    with mf.open("rb") as f:raw=f.read(MAX_MANIFEST+1)
    if len(raw)>MAX_MANIFEST:raise ValueError("manifest too large")
    m=json.loads(raw)
    if m.get("schema")!="staratlas-release-provenance-v1" or m.get("package_validated") is not True or m.get("source_commit_binding_verified") is not True:
        raise ValueError("unverified target manifest")
    rows=m.get("resource_records")
    if not isinstance(rows,list) or not 1<=len(rows)<=500 or m.get("resource_count")!=len(rows):
        raise ValueError("invalid resource list")
    package=m.get("package_files")
    if not isinstance(package,list) or not 1<=len(package)<=20000:raise ValueError("invalid target files")
    index={}
    for row in package:
        key=row["path"]
        if not isinstance(key,str) or key.casefold() in index:raise ValueError("duplicate target path")
        index[key.casefold()]=row
    seen=set();total=0
    for row in rows:
        rel=row["path"];size=row["size"];sha=row["sha256"]
        if not isinstance(rel,str) or not rel.startswith(PREFIXES) or rel.casefold() in seen or type(size) is not int or not 0<size<=MAX_TOTAL or not isinstance(sha,str) or not re.fullmatch("[0-9a-f]{64}",sha):
            raise ValueError("invalid resource row")
        seen.add(rel.casefold());total+=size
        if total>MAX_TOTAL:raise ValueError("resource size limit")
        target=index.get(("_internal/"+rel).casefold())
        if not target or (target["path"],target["size"],target["sha256"])!=("_internal/"+rel,size,sha):
            raise ValueError("resource/target mismatch")
        f=safe_file(internal,rel)
        if f.stat().st_size!=size:raise ValueError("resource size mismatch")
        with f.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=sha:raise ValueError("resource hash mismatch")
    # A resource cannot be silently removed from resource_records while
    # remaining declared in the target's resource namespaces.
    declared={k[len("_internal/"):] for k in index if k.startswith(tuple("_internal/"+p for p in PREFIXES))}
    if declared!=seen:raise ValueError("resource list incomplete")
    return len(rows)

def frozen_ready():
    if not getattr(sys,"frozen",False):return True
    try:
        verify_resources(Path(sys.executable).parent,Path(sys._MEIPASS))
        return True
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return False
