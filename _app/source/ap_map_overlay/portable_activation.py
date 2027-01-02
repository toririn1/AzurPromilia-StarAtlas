"""Transactional portable version pointer; leaves shared player data untouched."""
from __future__ import annotations
import hashlib,json,os,re,tempfile
from pathlib import Path
from dataclasses import dataclass
from . import build_lineage as lineage

TAG=re.compile(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?')
HEX=re.compile(r'[0-9a-f]{64}')
EXE='StarAtlas.exe'
class ActivationError(ValueError):pass
@dataclass(frozen=True)
class Version:
    tag:str
    exe_sha256:str

@dataclass(frozen=True)
class Pointer:
    current:Version
    previous:Version|None=None
    lineage:lineage.Lineage|None=None

def _dir(path):
    if not path.is_dir() or path.is_symlink() or path.is_junction():raise ActivationError('unsafe directory')
    return path

def _read(path):
    if not path.is_file() or path.is_symlink() or path.is_junction() or path.stat().st_size>4096:raise ActivationError('invalid install metadata')
    with path.open('rb') as f:raw=f.read(4097)
    if len(raw)>4096:raise ActivationError('invalid install metadata')
    obj=json.loads(raw)
    if not isinstance(obj,dict):raise ActivationError('invalid install metadata')
    return obj

def _root(root):
    root=_dir(Path(root).absolute());_dir(root/'state');_dir(root/'staratlas-versions')
    if _read(root/'.staratlas-portable.json')!={'schema':'staratlas-portable-v1'}:raise ActivationError('invalid portable marker')
    return root

def _tag(tag,digest):
    if not isinstance(tag,str) or len(tag)>80 or not TAG.fullmatch(tag) or not isinstance(digest,str) or not HEX.fullmatch(digest):raise ActivationError('invalid version identity')
    return Version(tag,digest)

def _hash(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def executable(root,v):
    root=_root(root);v=_tag(v.tag,v.exe_sha256);path=_dir(root/'staratlas-versions'/v.tag)/EXE
    if not path.is_file() or path.is_symlink() or path.is_junction() or _hash(path)!=v.exe_sha256:raise ActivationError('invalid executable')
    return path

def read_pointer(root):
    obj=_read(_root(root)/'active-version.json')
    if obj.get('schema')!='staratlas-active-v1':raise ActivationError('invalid pointer schema')
    current=_tag(obj.get('current'),obj.get('exe_sha256'));prev=obj.get('previous');previous=None
    if prev is not None:
        if not isinstance(prev,dict):raise ActivationError('invalid previous pointer')
        previous=_tag(prev.get('tag'),prev.get('exe_sha256'))
    if set(obj)-{"schema","current","exe_sha256","previous","lineage"} or (prev is not None and set(prev)!={"tag","exe_sha256"}):
        raise ActivationError("unknown pointer fields")
    try:line=lineage.parse_lineage(obj["lineage"]) if "lineage" in obj else None
    except ValueError as error:raise ActivationError("invalid pointer lineage") from error
    return Pointer(current,previous,line)

def _atomic_pointer(root,p):
    root=_root(root);path=root/'active-version.json';temp=None
    data={'schema':'staratlas-active-v1','current':p.current.tag,'exe_sha256':p.current.exe_sha256,'previous':None if p.previous is None else {'tag':p.previous.tag,'exe_sha256':p.previous.exe_sha256}}
    if p.lineage is not None:data['lineage']=p.lineage.as_dict()
    if path.is_symlink() or path.is_junction():raise ActivationError('linked pointer')
    try:
        with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=root,prefix='.active-version-',delete=False) as f:
            temp=Path(f.name);json.dump(data,f,separators=(',',':'));f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp and temp.exists():temp.unlink()

def activate_after_clean_exit(root,*,expected_current,target,clean_exit,verify_stage,launch,authorize=None):
    """Called only after normal app cleanup/instance mutex release. No touching state.

    verify_stage is the trusted staging verifier, not merely an exe hash check.
    launch is supplied by the application entry point; in tests it is synthetic.
    """
    if not clean_exit:raise ActivationError('shutdown not confirmed')
    root=_root(root)
    target=_tag(target.tag,target.exe_sha256)
    try:
        old,_=lineage.require_official(root,verify=True)
        target_line,_=lineage.package_lineage(root/'staratlas-versions'/target.tag,version=target,verify=True)
        if target_line!=lineage.OFFICIAL:raise lineage.LineageError("target is not official")
    except (OSError,ValueError,KeyError,TypeError) as error:
        raise ActivationError("unverified update lineage") from error
    from .release_channel import _key,tag_channel
    if tag_channel(target.tag)=='preview' and authorize is None:raise ActivationError('preview selection required')
    if old.current!=expected_current or _key(target.tag)<=_key(old.current.tag):
        raise ActivationError('version changed or downgrade requires recovery confirmation')
    old_exe=executable(root,old.current);new_exe=executable(root,target)
    if not verify_stage(new_exe.parent,target):raise ActivationError('staged package not verified')
    # Refuse to replace a pointer changed during stage verification.
    if read_pointer(root)!=old:raise ActivationError('pointer changed')
    try:
        if lineage.require_official(root,verify=True)[0]!=old or lineage.package_lineage(new_exe.parent,version=target,verify=True)[0]!=lineage.OFFICIAL:
            raise ActivationError("lineage changed")
    except (OSError,ValueError) as error:raise ActivationError("lineage changed") from error
    if authorize is not None:authorize()
    new=Pointer(target,old.current,lineage.OFFICIAL);_atomic_pointer(root,new)
    try:launch(new_exe)
    except OSError:
        if read_pointer(root)!=new:raise ActivationError("pointer changed during rollback")
        try:
            if lineage.package_lineage(old_exe.parent,version=old.current,verify=True)[0]!=lineage.OFFICIAL:
                raise ActivationError("rollback lineage mismatch")
        except (OSError,ValueError) as error:raise ActivationError("rollback lineage changed") from error
        _atomic_pointer(root,old)
        launch(old_exe)
        return False
    return True