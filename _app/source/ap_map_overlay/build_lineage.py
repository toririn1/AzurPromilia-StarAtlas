"""Local build identity and the official-update boundary (not DRM).

The manifest is a build contract, not a signature. Only an explicit maintainer
build can emit an official identity; normal source/fork builds are manual.
Legacy migration is limited to pinned, independently recorded official bytes.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import re,sys

OFFICIAL_REPO="toririn1/AzurPromilia-StarAtlas"
SCHEMA="staratlas-build-identity-v1"
CHANNEL_SCHEMA="staratlas-lineage-v1"
NOTICE_KO="직접 수정하면 공식 자동 업데이트가 중지됩니다. 개조한 기능이 덮어써지는 것을 방지하기 위한 조치입니다."
MANUAL_KO="개발·개조판은 공식 자동 업데이트를 사용하지 않습니다. FORKING.md에서 원본 변경사항을 선택해 적용할 수 있습니다."
UNKNOWN_KO="설치본의 공식 업데이트 계보를 확인할 수 없습니다. 기존 파일과 기록을 보호하기 위해 업데이트하지 않습니다."
_REPO=re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
_COMMIT=re.compile(r"[0-9a-f]{40}")
_HASH=re.compile(r"[0-9a-f]{64}")
# Verified release descriptor, archive SHA and canonical manifests from the
# published Beta18 artifact (not from a user installation).
LEGACY_BETA18={
    "tag":"v1.2.0-beta.18",
    "commit":"36b887941e941e8b73e49a2bc80a7754f2b37a44",
    "tree":"a4ef3602fed2cd3be669a86b9ba28eeb83e5c8eb2b6741d7fc4475fd114e0531",
    "exe":"1beb43afbdc33c2a996947221894f6df52ebffd97aedc6f65ac354feb35cca70",
    "manifest":"369da191c20bc709417fa916023c862f7dc15c05d004cfd699b1e3030b034f28",
    "delta":"fa019df27433a48f90139104aaa9d3737c1a08c07109fe004362a72573a652dd",
}
class LineageError(ValueError):pass

@dataclass(frozen=True)
class Lineage:
    kind:str
    project_id:str
    repository:str|None
    update_policy:str

    def as_dict(self):
        return {"schema":CHANNEL_SCHEMA,"kind":self.kind,"project_id":self.project_id,
                "repository":self.repository,"update_policy":self.update_policy}

OFFICIAL=Lineage("official",OFFICIAL_REPO,OFFICIAL_REPO,"official")

def parse_lineage(value):
    if not isinstance(value,dict) or set(value)!={"schema","kind","project_id","repository","update_policy"} or value["schema"]!=CHANNEL_SCHEMA:
        raise LineageError("unknown build lineage")
    kind,project,repo,policy=(value[k] for k in ("kind","project_id","repository","update_policy"))
    if not isinstance(project,str) or not _REPO.fullmatch(project) or any(x in (".","..") for x in project.split("/")):
        raise LineageError("invalid project identity")
    result=Lineage(kind,project,repo,policy)
    if result==OFFICIAL:return result
    if kind not in ("dev","fork") or policy!="manual" or repo is not None or project.casefold()==OFFICIAL_REPO.casefold():
        raise LineageError("unsupported update lineage")
    return result

def make_identity(commit,*,official_commit=None,fork_id=None,upstream_base=None):
    if not isinstance(commit,str) or not _COMMIT.fullmatch(commit):
        raise LineageError("exact clean source commit required")
    if official_commit is not None:
        if official_commit!=commit or fork_id is not None or upstream_base is not None:
            raise LineageError("official build requires exact maintainer commit")
        lineage=OFFICIAL
    else:
        lineage=Lineage("fork" if fork_id else "dev",fork_id or "local/source",None,"manual")
    parse_lineage(lineage.as_dict())
    if upstream_base is not None and (not isinstance(upstream_base,str) or not _COMMIT.fullmatch(upstream_base)):
        raise LineageError("invalid upstream base")
    return {"schema":SCHEMA,"lineage":lineage.as_dict(),"source_commit":commit,"upstream_base":upstream_base}

def manifest_lineage(manifest,*,legacy=False):
    if not isinstance(manifest,dict):raise LineageError("invalid build manifest")
    if "build_identity" not in manifest:
        # Old metadata may contain fork markers. Never interpret those as a
        # legacy official installation, even in a recovery catalog.
        if any(k in manifest for k in ("lineage","project_id","build_kind","update_channel","updater","upstream","repository","fork","modded")):
            raise LineageError("unknown explicit lineage")
        if legacy:return None
        raise LineageError("unverified legacy build")
    identity=manifest["build_identity"]
    if not isinstance(identity,dict) or set(identity)!={"schema","lineage","source_commit","upstream_base"} or identity["schema"]!=SCHEMA:
        raise LineageError("unknown build identity")
    commit=identity["source_commit"];base=identity["upstream_base"]
    if not isinstance(commit,str) or not _COMMIT.fullmatch(commit) or commit!=manifest.get("source_commit"):
        raise LineageError("build source identity mismatch")
    if base is not None and (not isinstance(base,str) or not _COMMIT.fullmatch(base)):
        raise LineageError("invalid upstream base")
    line=parse_lineage(identity["lineage"])
    if line==OFFICIAL and base is not None:raise LineageError("official build cannot be a fork")
    return line

def pinned_legacy(path,manifest):
    from . import portable_delta as d
    p=LEGACY_BETA18
    if manifest_lineage(manifest,legacy=True) is not None:return False
    if any(manifest.get(k)!=p[v] for k,v in (("release_tag","tag"),("source_commit","commit"),("package_tree_sha256","tree"),("exe_sha256","exe"))):
        return False
    return d.digest(manifest)==p["manifest"] and d.digest(d._read(Path(path)/d.DELTA))==p["delta"]

def package_lineage(path,*,version=None,verify=False,legacy_catalog=False):
    from . import portable_delta as d
    path=Path(path)
    if version is not None and (version.tag!=path.name or not d._tag(version.tag) or not _HASH.fullmatch(version.exe_sha256)):
        raise LineageError("invalid version identity")
    path=d._chain(path);m=d._read(path/d.BUILD)
    d.provenance(m,tag=path.name,exe=version.exe_sha256 if version is not None else None)
    if version is not None and version.tag!=path.name:raise LineageError("version identity changed")
    line=manifest_lineage(m,legacy=True)
    if line is None:
        if not legacy_catalog and not pinned_legacy(path,m):raise LineageError("unverified legacy build")
        line=OFFICIAL
    if verify:
        if (path/d.DELTA).exists():
            dm=d._read(path/d.DELTA)
            if not isinstance(dm,dict) or dm.get("schema")!=d.SCHEMA or dm.get("target_tag")!=m["release_tag"] or dm.get("target_commit")!=m["source_commit"] or dm.get("target_tree")!=m["package_tree_sha256"] or dm.get("target_manifest_sha256")!=d.digest(m):
                raise LineageError("changed delta provenance")
        d.verify_directory(path,m,has_delta=(path/d.DELTA).exists(),installed=True)
    return line,m

def current_lineage(root,*,verify=False,legacy_catalog=False):
    from . import portable_activation as a
    from . import portable_delta as d
    root=d._chain(a._root(root));p=a.read_pointer(root)
    line,m=package_lineage(root/"staratlas-versions"/p.current.tag,version=p.current,verify=verify,legacy_catalog=legacy_catalog)
    if p.lineage is not None and p.lineage!=line:raise LineageError("pointer lineage mismatch")
    # Legacy updater writes the v1 pointer without a lineage field. Permit
    # migration only from the exact official Beta18 predecessor, or the pinned
    # Beta18 itself. A new package root always writes explicit identity.
    if p.lineage is None and "build_identity" in m and not legacy_catalog:
        if line!=OFFICIAL or p.previous is None:
            raise LineageError("missing install lineage")
        prev=root/"staratlas-versions"/p.previous.tag
        previous,pm=package_lineage(prev,version=p.previous,verify=verify)
        if previous!=OFFICIAL or not pinned_legacy(prev,pm):raise LineageError("unverified migration predecessor")
    a.executable(root,p.current)
    if a.read_pointer(root)!=p:raise LineageError("pointer changed")
    return p,line,m

def require_official(root,*,verify=False):
    p,line,m=current_lineage(root,verify=verify)
    if line!=OFFICIAL:raise LineageError("official updates disabled for development or modified builds")
    return p,m

def require_release(release,*,legacy_catalog=False):
    from . import release_channel as c
    expected=c._asset_url(release.tag,release.archive_name or c._archive_names(release.tag,release.format=="delta",release.base_tag)[0])
    if release.archive_url!=expected:raise LineageError("update origin mismatch")
    if release.channel!=c.tag_channel(release.tag) or (release.channel=='preview' and release.format!='delta'):
        raise LineageError('release channel mismatch')
    if release.lineage is None and legacy_catalog and release.channel=='stable':return
    if release.lineage!=OFFICIAL or not isinstance(release.target_manifest_sha256,str) or not _HASH.fullmatch(release.target_manifest_sha256):
        raise LineageError("unverified release lineage")

def require_target(path,release,*,legacy_catalog=False,verify=True):
    from . import portable_delta as d
    require_release(release,legacy_catalog=legacy_catalog)
    line,m=package_lineage(path,verify=verify,legacy_catalog=legacy_catalog)
    if line!=OFFICIAL or m["release_tag"]!=release.tag or m["source_commit"]!=release.source_commit or m["exe_sha256"]!=release.exe_sha256:
        raise LineageError("target lineage or identity mismatch")
    if release.lineage is not None:
        if manifest_lineage(m,legacy=True)!=release.lineage or d.digest(m)!=release.target_manifest_sha256:
            raise LineageError("target manifest not bound to release")
    elif manifest_lineage(m,legacy=True) is not None:
        raise LineageError("explicit build requires explicit descriptor")
    return m

def status(root=None):
    if root is None:
        frozen=getattr(sys,"frozen",False)
        return {"build_kind":"unknown" if frozen else "dev","lineage":None,"official_auto_update":False,
                "message_ko":UNKNOWN_KO if frozen else MANUAL_KO}
    try:
        _,line,_=current_lineage(root)
        return {"build_kind":line.kind,"lineage":line.as_dict(),"official_auto_update":line==OFFICIAL,
                "message_ko":"공식판 업데이트 채널" if line==OFFICIAL else (line.project_id+' · '+MANUAL_KO)}
    except (OSError,ValueError,KeyError,TypeError):
        return {"build_kind":"unknown","lineage":None,"official_auto_update":False,"message_ko":UNKNOWN_KO}
