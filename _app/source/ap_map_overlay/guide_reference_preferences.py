"""Local, explicit Guide reference file preferences; never bundles reference data."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path,PureWindowsPath
import stat
import tempfile

from .app_meta import state_dir
from . import route_catalog as rc
from .guide_shared_import import GUIDE_SHA,ATLAS_SHA

PREF_MAX=32768
DIGESTS={"guide":GUIDE_SHA,"atlas":ATLAS_SHA}

@dataclass(frozen=True)
class Reference:
    path: str
    sha256: str
    data: bytes


def preference_file():
    return state_dir()/"guide_reference_preferences.json"


def _local_drive(drive):
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(drive+chr(92)) in (2,3,6)


def _local_path(value):
    if not isinstance(value,(str,Path)) or not 1<=len(str(value))<=8192:
        raise ValueError("\uc0ac\uc6a9\ud560 \uc218 \uc5c6\ub294 \ud30c\uc77c \uacbd\ub85c\uc785\ub2c8\ub2e4.")
    raw=str(value)
    p=Path(raw)
    if os.name=="nt":
        w=PureWindowsPath(raw)
        if (not w.is_absolute() or len(w.drive)!=2 or w.drive[1]!=":" or
                not w.drive[0].isascii() or not w.drive[0].isalpha() or
                any(part in (".","..") or ":" in part or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved() for part in w.parts[1:]) or
                not _local_drive(w.drive)):
            raise ValueError("\ub85c\uceec \ub514\uc2a4\ud06c\uc5d0 \uc788\ub294 JSON \ud30c\uc77c\ub9cc \uc0ac\uc6a9\ud560 \uc218 \uc788\uc2b5\ub2c8\ub2e4.")
    elif not p.is_absolute() or ".." in p.parts:
        raise ValueError("local absolute path required")
    if p.suffix.lower()!=".json":
        raise ValueError("JSON \ud30c\uc77c\uc744 \uc120\ud0dd\ud574 \uc8fc\uc138\uc694.")
    return p


def validate_reference(role,path):
    if role not in DIGESTS:
        raise ValueError("unknown reference")
    p=_local_path(path)
    # Preferences are untrusted input. Never follow junctions/symlinks or
    # network paths while reopening a previously selected local file.
    for component in (*reversed(p.parents),p):
        info=component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
            raise ValueError("\ub9c1\ud06c\ub41c \ud30c\uc77c/\ud3f4\ub354\ub294 \uc0ac\uc6a9\ud560 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("JSON \ud30c\uc77c\uc744 \uc120\ud0dd\ud574 \uc8fc\uc138\uc694.")
    with p.open("rb") as f:raw=f.read(rc.MAX_BYTES+1)
    if len(raw)>rc.MAX_BYTES:
        raise ValueError("\ud30c\uc77c\uc774 \ub108\ubb34 \ud07d\ub2c8\ub2e4. (8 MiB \uc81c\ud55c)")
    digest=hashlib.sha256(raw).hexdigest()
    if digest!=DIGESTS[role]:
        raise ValueError("\uac80\uc99d\ub41c \uae30\uc900 \uc9c0\ub3c4\uc640 \ub2e4\ub978 \ud30c\uc77c\uc785\ub2c8\ub2e4. \uc6d0\ubcf8 \ud30c\uc77c\uc744 \ub2e4\uc2dc \uc120\ud0dd\ud574 \uc8fc\uc138\uc694.")
    return Reference(str(p),digest,raw)


def load_preferences(path=None):
    """Read only our tiny path/hash record, never access referenced files."""
    p=Path(path) if path is not None else preference_file()
    try:
        info=p.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):return {}
        with p.open("rb") as f:raw=f.read(PREF_MAX+1)
        if len(raw)>PREF_MAX:return {}
        record=json.loads(raw,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
        if not isinstance(record,dict) or set(record)!={"version","references"} or type(record["version"]) is not int or record["version"]!=1:
            return {}
        rows=record["references"]
        if not isinstance(rows,dict) or set(rows)!=set(DIGESTS):return {}
        for role,item in rows.items():
            if not isinstance(item,dict) or set(item)!={"path","sha256"} or item["sha256"]!=DIGESTS[role]:return {}
            _local_path(item["path"])
        return {role:item["path"] for role,item in rows.items()}
    except (OSError,ValueError,TypeError,UnicodeError,RecursionError):
        return {}


def save_preferences(refs,remember,*,path=None):
    """Explicit setup continuation only, save path/hash only; no data bytes."""
    p=Path(path) if path is not None else preference_file()
    if type(remember) is not bool:raise ValueError("invalid preference choice")
    if not remember and not p.exists():return
    rows={}
    if remember:
        if set(refs)!=set(DIGESTS):raise ValueError("missing reference pair")
        for role,ref in refs.items():
            if not isinstance(ref,Reference) or ref.sha256!=DIGESTS[role] or hashlib.sha256(ref.data).hexdigest()!=ref.sha256:
                raise ValueError("unverified reference pair")
            _local_path(ref.path)
            rows[role]={"path":ref.path,"sha256":ref.sha256}
    payload=rc._encode({"version":1,"references":rows})
    if len(payload)>PREF_MAX:raise ValueError("preference too large")
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile("wb",dir=p.parent,prefix="guide_reference.",suffix=".tmp",delete=False) as f:
            tmp=Path(f.name);f.write(payload)
        os.replace(tmp,p)
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)
