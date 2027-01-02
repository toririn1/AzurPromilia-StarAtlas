"""Explicit same-root update channel selection, independent of other preferences.

Old local preview flag/folder are intentionally NOT migrated to remote opt-in.
No alternate URL, repo, poller, download path, or user-state migration.
"""
from dataclasses import dataclass
from pathlib import Path
import json,os,re,secrets,tempfile,threading
from . import portable_activation as a,portable_delta as d,release_channel as c,build_lineage as identity

FILE="update_channel_v1.json"
LOCK=threading.RLock()
class ChannelChanged(c.UpdateError):pass

@dataclass(frozen=True)
class Selection:
    channel:str="stable"
    epoch:str="default"
    warned:bool=False

def read(root):
    path=a._root(root)/"state"/FILE
    if not path.exists() and not path.is_symlink() and not path.is_junction():return Selection()
    d._safe(path)
    with path.open("rb") as f:raw=f.read(1025)
    if len(raw)>1024:raise c.UpdateError("invalid channel preference")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or set(obj)!={"schema","channel","epoch","warned"} or obj["schema"]!="staratlas-update-channel-v1" or obj["channel"] not in ("stable","preview") or not isinstance(obj["epoch"],str) or not re.fullmatch("[0-9a-f]{32}",obj["epoch"]) or type(obj["warned"]) is not bool or (obj["channel"]=="preview" and not obj["warned"]):
        raise c.UpdateError("invalid channel preference")
    return Selection(obj["channel"],obj["epoch"],obj["warned"])

def available(root):
    try:identity.require_official(root);return True
    except (OSError,ValueError,TypeError,KeyError):return False

def enabled(root):
    try:return read(root).channel=="preview"
    except (OSError,ValueError,TypeError,KeyError):return False

def set_enabled(root,on):
    with LOCK:
        root=a._root(root);identity.require_official(root)
        old=read(root);selected="preview" if on else "stable"
        if old.channel==selected:return old
        result=Selection(selected,secrets.token_hex(16),old.warned or bool(on))
        path=root/"state"/FILE;tmp=None
        try:
            if path.exists() or path.is_symlink() or path.is_junction():d._safe(path)
            with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=path.parent,prefix=".update-channel-",delete=False) as f:
                tmp=Path(f.name);json.dump(dict(schema="staratlas-update-channel-v1",channel=result.channel,epoch=result.epoch,warned=result.warned),f);f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if tmp is not None and tmp.exists():tmp.unlink()
        return result

def require_selection(root,expected):
    try:actual=read(root)
    except (OSError,ValueError,TypeError,KeyError) as error:raise ChannelChanged("channel preference unavailable") from error
    if actual!=expected:raise ChannelChanged("update channel changed")
    return actual

def require_offer(root,release):
    try:actual=read(root)
    except (OSError,ValueError,TypeError,KeyError) as error:raise ChannelChanged("channel preference unavailable") from error
    if actual.channel!=release.channel or actual.epoch!=release.selection_epoch or c.tag_channel(release.tag)!=actual.channel:
        raise ChannelChanged("stale or wrong-channel offer")
    return actual

def installed_channel(root):
    p,_=identity.require_official(root)
    return c.tag_channel(p.current.tag)

def status_text(root):
    p,_=identity.require_official(root)
    installed=c.tag_channel(p.current.tag);selected=read(root).channel
    names={"stable":"안정판","preview":"테스트판"}
    text=f"현재 설치: {names[installed]} · 받을 업데이트: {names[selected]}"
    if installed=="preview" and selected=="stable":
        text+="\n현재 테스트판과 기록은 유지됩니다. 더 새로운 안정판이 준비되면 업데이트할 수 있어요."
    return text
