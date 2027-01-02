"""Bounded, local-only updater diagnostics and failed artifact memory."""
from __future__ import annotations
import json,os,re,tempfile,threading,time
from pathlib import Path
from . import diagnostics

EVENT_FILE='update_events.jsonl'
FAILURE_FILE='failed_update.json'
MAX_EVENT_BYTES=64*1024
_lock=threading.Lock()


def _path(root,name):
    state=Path(root)/'state'
    if not state.is_dir() or state.is_symlink() or state.is_junction():raise OSError('unsafe state folder')
    folder=state/'logs'
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or folder.is_junction():raise OSError('unsafe log folder')
    path=folder/name
    if path.is_symlink() or path.is_junction() or (path.exists() and not path.is_file()):raise OSError('unsafe log file')
    return path


def _atomic(path,data):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.support-event-',delete=False) as f:
            tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and tmp.exists():tmp.unlink()


def _identity(value):
    if value is None:return {}
    tag=getattr(value,'tag','');sha=getattr(value,'exe_sha256','')
    return {'tag':tag,'exe_sha256':sha} if isinstance(tag,str) and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+(?:-(?:beta|preview)\.[0-9]+)?',tag) and isinstance(sha,str) and re.fullmatch(r'[0-9a-f]{64}',sha) else {}


def record(root,stage,result,*,target=None,error=None):
    if root is None:return
    try:
        event={'time':time.strftime('%Y-%m-%d %H:%M:%S'), 'stage':str(stage)[:40], 'result':str(result)[:40], **_identity(target)}
        if error is not None:
            event.update(error=type(error).__name__, detail=diagnostics.redact(str(error))[:360], errno=getattr(error,'errno',None),winerror=getattr(error,'winerror',None))
        line=(json.dumps(event,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf8')
        with _lock:
            path=_path(root,EVENT_FILE);old=b''
            if path.exists():
                with path.open('rb') as f:f.seek(max(0,path.stat().st_size-MAX_EVENT_BYTES));old=f.read(MAX_EVENT_BYTES)
            lines=(old+line).splitlines(keepends=True)
            n=sum(map(len,lines))
            while n>MAX_EVENT_BYTES and lines:n-=len(lines.pop(0))
            _atomic(path,b''.join(lines))
    except (OSError,ValueError,TypeError):pass


def mark_failed(root,target,error=None):
    ident=_identity(target)
    if not ident:return
    try:
        with _lock:_atomic(_path(root,FAILURE_FILE),json.dumps(ident,separators=(',',':')).encode('ascii'))
    except (OSError,ValueError):pass
    record(root,'activation','startup_failed',target=target,error=error)


def is_failed(root,target):
    try:
        path=_path(root,FAILURE_FILE)
        if not path.is_file() or path.stat().st_size>1024:return False
        return json.loads(path.read_text(encoding='utf8'))==_identity(target)
    except (OSError,ValueError,TypeError):return False