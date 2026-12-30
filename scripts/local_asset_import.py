"""Import only verified, user-selected original StarAtlas resources locally.
Does not inspect game files, redistribute source assets, or access a network.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib,json,os,re,shutil,stat,tempfile,zipfile
from pathlib import Path,PurePosixPath

MANIFEST_SHA256="a17124aef26e6acdaadfedd937520582a1bc3fea49d620ff0d093bc6abd71afa"
UPSTREAM_COMMIT="08e5f5e3654d64588c72a1bc51093aa15a8e8767"
UPSTREAM_ARCHIVE="https://github.com/hikari1995/AzurPromilia-StarAtlas/archive/"+UPSTREAM_COMMIT+".zip"
HEX=re.compile(r"[0-9a-f]{64}")
TAG=re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?")
ALLOWED_TOP=("raw_apbm/","native_atlas/","ap_map_overlay/static/assets/")
MAX_BYTES=150*1024**2
class AssetError(ValueError):pass
@dataclass(frozen=True)
class Entry:
    path: PurePosixPath
    size: int
    sha256: str

def _path(value):
    if not isinstance(value,str) or not any(value.startswith(p) for p in ALLOWED_TOP):raise AssetError("unexpected resource")
    parts=value.split("/")
    if any(not p or p in (".","..") or p.endswith(("."," ")) or any(c in p for c in '\\:<>"|?*') or any(ord(c)<32 for c in p) for p in parts):raise AssetError("unsafe resource path")
    return PurePosixPath(*parts)

def load_manifest(path,*,digest=MANIFEST_SHA256):
    raw=Path(path).read_bytes()
    if len(raw)>512*1024 or hashlib.sha256(raw).hexdigest()!=digest:raise AssetError("resource list verification failed")
    obj=json.loads(raw)
    if obj.get("schema")!="staratlas-local-upstream-assets-v1" or obj.get("upstream_commit")!=UPSTREAM_COMMIT:raise AssetError("unknown resource version")
    rows=obj.get("resource_records");result=[];seen=set();total=0
    if not isinstance(rows,list) or not 1<=len(rows)<=500:raise AssetError("invalid resource list")
    for row in rows:
        rel=_path(row["path"]);size=row["size"];h=row["sha256"];k=str(rel).casefold()
        if k in seen or type(size) is not int or not 0<size<=MAX_BYTES or not isinstance(h,str) or not HEX.fullmatch(h):raise AssetError("invalid resource entry")
        seen.add(k);total+=size;result.append(Entry(rel,size,h))
    if total>MAX_BYTES:raise AssetError("resource size exceeded")
    return tuple(result)

def _plain(path):
    return not path.is_symlink() and not path.is_junction()

def _local_root(source,entries):
    source=Path(source).absolute()
    if not source.is_dir() or not _plain(source):raise AssetError("select the original StarAtlas folder")
    roots=[source,source/"_internal"]
    # Official portable ZIPs often include one enclosing folder. No recursive
    # scanning or game directory access: only the explicitly selected folder's
    # immediate children, and only their exact _internal resource locations.
    roots.extend(child/"_internal" for child in source.iterdir() if child.is_dir() and _plain(child))
    pointer=source/"active-version.json"
    if pointer.is_file() and _plain(pointer) and pointer.stat().st_size<=4096:
        obj=json.loads(pointer.read_bytes());tag=obj.get("current")
        if obj.get("schema")=="staratlas-active-v1" and isinstance(tag,str) and TAG.fullmatch(tag):
            dirs=[source/"staratlas-versions",source/"staratlas-versions"/tag,source/"staratlas-versions"/tag/"_internal"]
            if all(d.is_dir() and _plain(d) for d in dirs):roots.insert(0,dirs[-1])
    matches=[root for root in roots if root.is_dir() and _plain(root) and (root/entries[0].path).is_file()]
    if len(matches)==1:return matches[0]
    raise AssetError("select one original StarAtlas folder")

def _plain_file(root,rel):
    p=root
    for comp in rel.parts:
        p=p/comp
        if not _plain(p):raise AssetError("linked resource rejected")
    if not p.is_file() or p.resolve().is_relative_to(root.resolve()) is False:raise AssetError("resource file missing")
    return p

def _text_resource(entry):
    # Upstream Git source archives use LF; local Windows builds may use CRLF.
    # Only known UTF-8 source-data suffixes are normalized, and only to the exact
    # expected size and SHA-256, never by accepting a semantic difference.
    return entry.path.suffix in (".json",".js",".svg") and entry.size<=2*1024**2

def _verify_stream(inp,entry,out=None):
    if _text_resource(entry):
        raw=inp.read(min(MAX_BYTES,entry.size*2)+1)
        if len(raw)>entry.size*2:raise AssetError("resource size mismatch")
        normalized=raw.replace(b"\r\n",b"\n")
        for candidate in (raw,normalized,normalized.replace(b"\n",b"\r\n")):
            if len(candidate)==entry.size and hashlib.sha256(candidate).hexdigest()==entry.sha256:
                if out is not None:out.write(candidate)
                return
        raise AssetError(f"resource mismatch: {entry.path}")
    h=hashlib.sha256();n=0
    for block in iter(lambda:inp.read(1024*1024),b""):
        n+=len(block)
        if n>entry.size:raise AssetError("resource size mismatch")
        h.update(block)
        if out is not None:out.write(block)
    if n!=entry.size or h.hexdigest()!=entry.sha256:raise AssetError(f"resource mismatch: {entry.path}")

def _zip_members(z,entries):
    names={};seen=set()
    if len(z.infolist())>100000:raise AssetError("archive too large")
    for i in z.infolist():
        name=i.filename;key=name.casefold()
        if key in seen:raise AssetError("ambiguous archive entries")
        seen.add(key);names[name]=i
    first=entries[0].path.as_posix();suffix="/"+first
    prefixes=[n[:-len(first)] for n in names if n==first or n.endswith(suffix)]
    # Only a normal source ZIP prefix or an existing StarAtlas portable package's
    # explicit version directory can supply resources.
    def safe_prefix(p):
        parts=p.rstrip("/").split("/") if p else []
        if any(not x or x in (".","..") or x.endswith(("."," ")) or any(c in x for c in '\\:<>"|?*') for x in parts):return False
        if len(parts)<=1:return True
        if len(parts)==2 and parts[-1]=="_internal":return True
        suffix="/".join(parts[-3:])
        return len(parts) in (3,4) and bool(re.fullmatch(r"staratlas-versions/v[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?/_internal",suffix))
    prefixes=[p for p in prefixes if safe_prefix(p)]
    if len(prefixes)!=1:raise AssetError("select one original StarAtlas archive")
    prefix=prefixes[0];result={}
    for entry in entries:
        info=names.get(prefix+entry.path.as_posix())
        if info is None or info.is_dir() or info.flag_bits&1 or stat.S_IFMT(info.external_attr>>16) not in (0,stat.S_IFREG) or info.external_attr&0x400 or (info.file_size!=entry.size and (not _text_resource(entry) or not 0<info.file_size<=entry.size*2)):raise AssetError("archive resource missing or unsafe")
        result[entry.path]=info
    return result

def verify_or_import(source,entries,destination=None):
    """Verify source, optionally create a new local asset directory atomically."""
    if not entries:raise AssetError("empty resource list")
    source=Path(source).absolute();stage=None;target=None
    if destination is not None:
        target=Path(destination).absolute()
        if target.exists() or not _plain(target.parent) or not target.parent.is_dir():raise AssetError("choose a new resource folder")
        if shutil.disk_usage(target.parent).free<sum(e.size for e in entries)+1024**2:raise AssetError("not enough space")
        stage=Path(tempfile.mkdtemp(prefix=".asset-import-",dir=target.parent))
    def process(entry,inp):
        if stage is None:_verify_stream(inp,entry);return
        dst=stage/entry.path;dst.parent.mkdir(parents=True,exist_ok=True)
        with dst.open("xb") as out:_verify_stream(inp,entry,out)
    try:
        if source.is_file() and _plain(source):
            with zipfile.ZipFile(source) as z:
                members=_zip_members(z,entries)
                for entry in entries:
                    with z.open(members[entry.path]) as inp:process(entry,inp)
        else:
            root=_local_root(source,entries)
            for entry in entries:
                with _plain_file(root,entry.path).open("rb") as inp:process(entry,inp)
        if stage is not None:
            if target.exists():raise AssetError("resource folder already exists")
            stage.rename(target);stage=None
        return {"files":len(entries),"bytes":sum(e.size for e in entries)}
    finally:
        if stage is not None and stage.parent==target.parent and stage.name.startswith(".asset-import-") and _plain(stage):shutil.rmtree(stage)
