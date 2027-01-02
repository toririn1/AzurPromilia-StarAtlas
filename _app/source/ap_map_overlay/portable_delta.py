"""Reconstruct a code-only release from an exact verified local package."""
from __future__ import annotations
import hashlib,json,os,re,shutil,stat,tempfile,zipfile
from pathlib import Path
from . import portable_update as u,portable_activation as a,build_lineage as identity

BUILD="BUILD_PROVENANCE.json"
DELTA="DELTA_PROVENANCE.json"
SCHEMA="staratlas-code-delta-v1"
DOCS={"LICENSE","README_KO.md","README_EN.md","README_LOCAL_KO.md","README_发布说明.txt",
      "README_CAPTURE_VISIBILITY.md","README_WORKSHOP_ACCESS.md","README_EASY_ROUTE_NEXT.md",
      "README_FAMILY_INDEX_NEXT.md","README_FLIGHT_ROUTE_NEXT.md","ASSET_ATTRIBUTIONS.md","THIRD_PARTY_NOTICES.md","AGENTS.md","FORKING.md","README_MCP_NEXT.md"}
CODE={"_internal/ap_map_overlay/static/app.js","_internal/ap_map_overlay/static/style.css",
      "_internal/ap_map_overlay/static/index.html"}
class RecoveryRequired(u.UpdateError):pass

def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf8")
def digest(obj):return hashlib.sha256(canonical(obj)).hexdigest()
def _hex(v,n=64):return isinstance(v,str) and re.fullmatch("[0-9a-f]{%d}"%n,v) is not None
def _tag(v):return isinstance(v,str) and len(v)<=80 and u.TAG.fullmatch(v) is not None
def _safe(path,*,directory=False):
    st=path.lstat()
    if path.is_symlink() or getattr(st,"st_file_attributes",0)&0x400 or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)):
        raise u.UpdateError("linked or nonregular package path")
    return path
def _chain(path):
    path=Path(path).absolute()
    for p in reversed((path,*path.parents)):_safe(p,directory=True)
    return path
def _rel(raw):
    p=u._path(raw)
    if raw!=p.as_posix() or any(x.split(".")[0].upper() in {"COM¹","COM²","COM³","LPT¹","LPT²","LPT³"} for x in p.parts):
        raise u.UpdateError("noncanonical path")
    return p.as_posix()
def _json_bytes(raw):
    if len(raw)>u.MAX_MANIFEST:raise u.UpdateError("oversized manifest")
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise u.UpdateError("duplicate metadata key")
            d[k]=v
        return d
    try:return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(u.UpdateError("invalid constant")))
    except (ValueError,UnicodeError) as e:raise u.UpdateError("invalid metadata") from e
def _read(path):
    _safe(path)
    with path.open("rb") as f:return _json_bytes(f.read(u.MAX_MANIFEST+1))
def rows(records):
    if not isinstance(records,list) or not 1<=len(records)<=u.MAX_FILES:raise u.UpdateError("invalid records")
    result={};aliases={};total=0
    for r in records:
        if not isinstance(r,dict):raise u.UpdateError("invalid record")
        p=_rel(r.get("path"));size=r.get("size");h=r.get("sha256")
        if p.casefold() in {BUILD.casefold(),DELTA.casefold()} or p.casefold() in result or type(size) is not int or not 0<=size<=u.MAX_FILE or not _hex(h):
            raise u.UpdateError("invalid file record")
        total+=size
        if total>u.MAX_TOTAL:raise u.UpdateError("package too large")
        parts=p.split("/")
        for i in range(1,len(parts)+1):
            prefix="/".join(parts[:i]);k=prefix.casefold()
            if aliases.setdefault(k,prefix)!=prefix:raise u.UpdateError("case alias")
        result[p.casefold()]=(p,size,h)
    if any(parent.as_posix().casefold() in result for p,_,_ in result.values() for parent in u._path(p).parents if parent.as_posix()!="."):
        raise u.UpdateError("file parent collision")
    return {p:(size,h) for p,size,h in result.values()}
def provenance(p,*,tag=None,commit=None,tree=None,exe=None,local_only=False):
    if not isinstance(p,dict) or p.get("schema")!="staratlas-release-provenance-v1" or p.get("stage")!="local_package_validated" or any(p.get(k) is not True for k in ("package_validated","source_commit_binding_verified","release_isolation_screen_passed")):
        raise u.UpdateError("unverified local package")
    if type(p.get("public_distribution_approved")) is not bool or (local_only and p["public_distribution_approved"] is not False):
        raise u.UpdateError("invalid full-package approval")
    if not _tag(p.get("release_tag")) or not _hex(p.get("source_commit"),40) or not _hex(p.get("exe_sha256")):
        raise u.UpdateError("invalid package identity")
    r=rows(p.get("package_files"))
    if digest(p["package_files"])!=p.get("package_tree_sha256") or r.get("StarAtlas.exe",(None,None))[1]!=p["exe_sha256"] or not any(k.startswith("_internal/") for k in r):
        raise u.UpdateError("invalid package tree")
    for field,value in (("release_tag",tag),("source_commit",commit),("package_tree_sha256",tree),("exe_sha256",exe)):
        if value is not None and p.get(field)!=value:raise u.UpdateError("package identity mismatch")
    return r
def verify_directory(path,p,*,has_delta=False,installed=False):
    path=_chain(path);r=provenance(p);actual={};keys=set()
    def error(e):raise e
    for current,dirs,files in os.walk(path,followlinks=False,onerror=error):
        for name in tuple(dirs):
            folder=_safe(Path(current)/name,directory=True)
            # Mutable diagnostic data is not package content. A previous app
            # may have created it with a more restrictive administrator ACL.
            # Do not enumerate, copy, open, delete, or change permissions on it.
            # This exception is only for a real root-level logs directory of
            # an installed base that declares no immutable files there.
            if installed and Path(current)==path and name=="logs" and not any(k.casefold().startswith("logs/") for k in r):
                dirs.remove(name)
        for name in files:
            f=_safe(Path(current)/name);rel=_rel(f.relative_to(path).as_posix());key=rel.casefold()
            if key in keys:raise u.UpdateError("case alias")
            keys.add(key);actual[rel]=f
            if len(actual)>u.MAX_FILES+2:raise u.UpdateError("too many files")
    expected=set(r)|{BUILD}|({DELTA} if has_delta else set())
    if set(actual)!=expected:raise u.UpdateError("unexpected or missing package files")
    if _read(actual[BUILD])!=p:raise u.UpdateError("manifest changed")
    for rel,(size,h) in r.items():
        if u._digest(actual[rel],u.MAX_FILE)!=(size,h):raise u.UpdateError("package file mismatch")
    return r
def allowed_payload(path):
    if path=="StarAtlas.exe" or path in DOCS or path in CODE:return True
    if not path.startswith("THIRD_PARTY_LICENSES/"):return False
    name=path.rsplit("/",1)[-1]
    if Path(name).suffix.lower() not in {".txt",".md",".rst",".json",".apache",".bsd",""}:return False
    return name=="INVENTORY.json" or bool(re.match(r"(?i)^(license|copying|notice|copyright)(?:[-_.].*)?$",name)) or ("/licenses/" in path.lower() and Path(name).suffix.lower() in {".txt",".md",".rst",""})
def payload_plan(base,target):
    b=provenance(base);t=provenance(target,local_only=True)
    bl=identity.manifest_lineage(base,legacy=True);tl=identity.manifest_lineage(target,legacy=True)
    if bl is not None or tl is not None:
        if tl!=identity.OFFICIAL or not (bl==identity.OFFICIAL or bl is None and digest(base)==identity.LEGACY_BETA18["manifest"]):
            raise u.UpdateError("cross-lineage or manual-only delta")
    # Assets and runtime are copied only if the exact record is unchanged.
    if any(k not in t or t[k]!=v for k,v in b.items() if not allowed_payload(k)) or any(k not in b or b[k]!=v for k,v in t.items() if not allowed_payload(k)):
        raise RecoveryRequired("unchanged local assets/runtime required")
    required={"StarAtlas.exe","LICENSE","THIRD_PARTY_NOTICES.md","THIRD_PARTY_LICENSES/INVENTORY.json"}
    if not required<=set(t):raise u.UpdateError("license documentation missing")
    if t["StarAtlas.exe"]==b.get("StarAtlas.exe"):raise u.UpdateError("new executable required")
    selected=sorted(k for k in t if t[k]!=b.get(k) or k in required or k.startswith("THIRD_PARTY_LICENSES/"))
    if any(not allowed_payload(k) for k in selected):raise u.UpdateError("payload not allowed")
    return [{"path":k,"size":t[k][0],"sha256":t[k][1]} for k in selected]
def review_subject(base,target,payload):
    return {"base_tag":base["release_tag"],"base_tree":base["package_tree_sha256"],
            "target_tag":target["release_tag"],"target_commit":target["source_commit"],
            "target_tree":target["package_tree_sha256"],"payload_sha256":digest(payload),
            "target_manifest_sha256":digest(target)}
def make_manifest(base,target,review):
    payload=payload_plan(base,target);subject=review_subject(base,target,payload)
    if review!={"status":"reviewed_code_delta_only","subject":subject}:
        raise u.UpdateError("explicit exact delta publish review required")
    return {"schema":SCHEMA,**subject,"payload":payload,"publish_review":review}
def _manifest_matches(m,target,release):
    if not isinstance(m,dict) or m.get("schema")!=SCHEMA or digest(m)!=release.delta_manifest_sha256:
        raise u.UpdateError("delta manifest mismatch")
    subject={"base_tag":release.base_tag,"base_tree":release.base_tree,"target_tag":release.tag,
             "target_commit":release.source_commit,"target_tree":release.target_tree,
             "payload_sha256":digest(m.get("payload")),"target_manifest_sha256":digest(target)}
    if any(m.get(k)!=v for k,v in subject.items()) or m.get("publish_review")!={"status":"reviewed_code_delta_only","subject":subject}:
        raise u.UpdateError("delta review mismatch")
    if set(m)!={"schema","payload","publish_review",*subject}:raise u.UpdateError("unexpected manifest fields")
    return rows(m["payload"])
def verify_target(path,release,base=None):
    path=_chain(path);target=_read(path/BUILD);m=_read(path/DELTA)
    provenance(target,tag=release.tag,commit=release.source_commit,tree=release.target_tree,exe=release.exe_sha256,local_only=True)
    line=identity.manifest_lineage(target,legacy=True)
    if line is not None or release.lineage is not None:
        if line!=identity.OFFICIAL or release.lineage!=line or release.target_manifest_sha256!=digest(target):
            raise u.UpdateError("delta target lineage mismatch")
    payload=_manifest_matches(m,target,release);r=verify_directory(path,target,has_delta=True)
    if any(not allowed_payload(k) or r.get(k)!=v for k,v in payload.items()):raise u.UpdateError("invalid payload")
    if base is not None and m!=make_manifest(base,target,m["publish_review"]):raise u.UpdateError("invalid reconstruction plan")
    return path
def verified_base(root,release):
    try:
        root=_chain(root);_safe(root/"state",directory=True);_safe(root/".staratlas-portable.json");_safe(root/"active-version.json");pointer=a.read_pointer(root)
        if pointer.current.tag!=release.base_tag:raise RecoveryRequired("different installed version")
        path=_chain(root/"staratlas-versions"/release.base_tag)
        p=_read(path/BUILD);provenance(p,tag=release.base_tag,tree=release.base_tree,exe=pointer.current.exe_sha256)
        if (path/DELTA).exists():
            old=_read(path/DELTA)
            if not isinstance(old,dict) or old.get("schema")!=SCHEMA or old.get("target_tree")!=p["package_tree_sha256"] or old.get("target_manifest_sha256")!=digest(p):
                raise u.UpdateError("invalid prior delta metadata")
        verify_directory(path,p,has_delta=(path/DELTA).exists(),installed=True)
        return pointer,path,p
    except (OSError,ValueError) as e:raise RecoveryRequired("local base missing or changed") from e
def _write_verified(inp,dest,size,h):
    dest.parent.mkdir(parents=True,exist_ok=True)
    n=0;sha=hashlib.sha256()
    with dest.open("xb") as out:
        for block in iter(lambda:inp.read(1024*1024),b""):
            n+=len(block)
            if n>size:raise u.UpdateError("expanded size mismatch")
            sha.update(block);out.write(block)
    if (n,sha.hexdigest())!=(size,h):raise u.UpdateError("file hash mismatch")
def stage_delta(archive,root,release,*,legacy_recovery=False):
    if not _tag(release.tag) or not _tag(release.base_tag) or release.tag==release.base_tag:raise u.UpdateError("invalid release")
    root=_chain(root);pointer,base_dir,base=verified_base(root,release)
    if not legacy_recovery:
        identity.require_official(root,verify=True)
    identity.require_release(release,legacy_catalog=legacy_recovery)
    versions=_chain(root/"staratlas-versions");target_dir=versions/release.tag
    if target_dir.exists() or target_dir.is_symlink() or target_dir.is_junction():raise u.UpdateError("existing target")
    archive=Path(archive);_chain(archive.absolute().parent);_safe(archive)
    if u._digest(archive)!=(release.archive_size,release.archive_sha256):raise u.UpdateError("archive digest mismatch")
    stage=None;stage_marker=None
    from .portable_cleanup import mark_stage,clear_stage_marker
    try:
        with zipfile.ZipFile(archive) as z:
            entries=z.infolist();index={};total=0
            if not 3<=len(entries)<=u.MAX_FILES+2:raise u.UpdateError("entry count")
            for e in entries:
                name=_rel(e.filename);mode=(e.external_attr>>16)&0xffff
                if e.is_dir() or name.casefold() in index or e.flag_bits&1 or stat.S_IFMT(mode) not in (0,stat.S_IFREG) or e.external_attr&0x400 or e.file_size>u.MAX_FILE:
                    raise u.UpdateError("unsafe delta entry")
                index[name.casefold()]=e;total+=e.file_size
                if total>u.MAX_TOTAL:raise u.UpdateError("archive size")
            def metadata(name):
                e=index.get(name.casefold())
                if e is None or e.filename!=name or e.file_size>u.MAX_MANIFEST:raise u.UpdateError("missing metadata")
                return _json_bytes(z.read(e))
            p=metadata(BUILD);m=metadata(DELTA)
            records=provenance(p,tag=release.tag,commit=release.source_commit,tree=release.target_tree,exe=release.exe_sha256,local_only=True)
            line=identity.manifest_lineage(p,legacy=True)
            if line is not None or release.lineage is not None:
                if line!=identity.OFFICIAL or release.lineage!=line or digest(p)!=release.target_manifest_sha256:
                    raise u.UpdateError("delta target lineage mismatch")
            elif not legacy_recovery:raise u.UpdateError("legacy descriptor not eligible for normal update")
            payload=_manifest_matches(m,p,release)
            if m!=make_manifest(base,p,m["publish_review"]) or set(e.filename for e in entries)!=set(payload)|{BUILD,DELTA}:
                raise u.UpdateError("unexpected delta payload")
            if shutil.disk_usage(versions).free<sum(n for n,_ in records.values())+u.MAX_MANIFEST*2:raise u.UpdateError("not enough free space")
            stage=Path(tempfile.mkdtemp(prefix=".delta-stage-",dir=versions))
            stage_marker=mark_stage(root,stage)
            for name,(size,h) in records.items():
                dest=stage/name
                if name in payload:
                    entry=index[name.casefold()]
                    if entry.file_size!=size:raise u.UpdateError("payload size mismatch")
                    with z.open(entry) as inp:_write_verified(inp,dest,size,h)
                else:
                    src=base_dir/name
                    _chain(src.parent);_safe(src)
                    with src.open("rb") as inp:_write_verified(inp,dest,size,h)
            for name,obj in ((BUILD,p),(DELTA,m)):(stage/name).write_bytes(canonical(obj))
            verify_target(stage,release,base)
        if a.read_pointer(root)!=pointer or u._digest(archive)!=(release.archive_size,release.archive_sha256) or target_dir.exists():raise u.UpdateError("base, archive or target changed")
        if not legacy_recovery and identity.require_official(root,verify=True)[0]!=pointer:raise u.UpdateError("lineage changed")
        os.rename(stage,target_dir);stage=None
        return target_dir
    finally:
        if stage is not None:shutil.rmtree(stage,ignore_errors=True)
        clear_stage_marker(stage_marker,stage)
