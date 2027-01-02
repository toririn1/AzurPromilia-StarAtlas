"""Local, exact-identity catalog shortcuts. No route contents, no network or polling."""
import json,os,tempfile
from pathlib import Path
from .app_meta import state_dir
from .route_catalog import HEX,_unique,_parse_constant
MAX_BYTES=65536
MAX_FAVORITES=100
MAX_RECENT=20

def identity(entry):
    if not isinstance(entry,dict):return None
    x,y=entry.get("key"),entry.get("payload_sha256")
    if not isinstance(x,str) or not isinstance(y,str) or not HEX.fullmatch(x) or not HEX.fullmatch(y):return None
    return x,y

def preference_file():return state_dir()/"route_catalog_bookmarks.json"
def _rows(raw,limit):
    if not isinstance(raw,list):return []
    rows=[];seen=set()
    for pair in raw:
        if not isinstance(pair,list) or len(pair)!=2:continue
        key=identity({"key":pair[0],"payload_sha256":pair[1]})
        if key is not None and key not in seen:
            rows.append(key);seen.add(key)
            if len(rows)>=limit:break
    return rows

def load(path=None):
    path=Path(path) if path is not None else preference_file()
    try:
        with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:return {"favorites":[],"recent":[]}
        data=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=_parse_constant)
        if not isinstance(data,dict) or type(data.get("version")) is not int or data["version"]!=1:return {"favorites":[],"recent":[]}
        return {"favorites":_rows(data.get("favorites"),MAX_FAVORITES),"recent":_rows(data.get("recent"),MAX_RECENT)}
    except (OSError,ValueError,TypeError,UnicodeError):return {"favorites":[],"recent":[]}

def _write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True);tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
            tmp=Path(f.name);json.dump({"version":1,**data},f,ensure_ascii=False,separators=(",",":"))
        os.replace(tmp,path)
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)

def change(entry,action,*,path=None):
    """Explicit user action or only after confirmed successful route activation."""
    key=identity(entry)
    if key is None:raise ValueError("경로 식별 정보가 올바르지 않습니다.")
    path=Path(path) if path is not None else preference_file()
    data=load(path)
    if action=="toggle":
        if key in data["favorites"]:data["favorites"].remove(key)
        elif len(data["favorites"])>=MAX_FAVORITES:raise ValueError("즐겨찾기는 최대 100개입니다. 기존 항목을 해제해 주세요.")
        else:data["favorites"].insert(0,key)
    elif action=="started":
        data["recent"]=[key]+[k for k in data["recent"] if k!=key][:MAX_RECENT-1]
    elif action=="remove_recent":
        data["recent"]=[k for k in data["recent"] if k!=key]
    else:raise ValueError("Unknown bookmark action")
    _write(path,data)
    return data

def filter_rows(rows,data,mode):
    if mode=="all":return rows
    if mode not in ("favorites","recent"):raise ValueError("Unknown bookmark view")
    rank={key:i for i,key in enumerate(data[mode])}
    return sorted((r for r in rows if identity(r["entry"]) in rank),key=lambda r:rank[identity(r["entry"])])
