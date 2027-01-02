"""Bounded, local public-workshop cache. No periodic requests or account data."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from . import app_meta, route_catalog as rc, workshop_client as ws

LIMIT=100
MAX_BYTES=512*1024
SOURCE="staratlas-workshop"
FILE="workshop_public_cache.json"

def cache_path():
    return app_meta.state_dir()/FILE

def _text(v,limit):
    if not isinstance(v,str) or len(v)>limit or any(ord(c)<32 and c not in "\n\t" for c in v):
        raise ValueError("잘못된 공개 경로 정보")
    v.encode("utf-8")
    return v

def _optional_stamp(value):
    if not isinstance(value,str) or not 10<=len(value)<=64:return ""
    try:
        d=datetime.fromisoformat(value.replace("Z","+00:00"))
        return d.isoformat() if d.tzinfo is not None else ""
    except (ValueError,OverflowError):return ""

def normalize(result):
    rows=result.get("items")
    if not isinstance(rows,list) or len(rows)>LIMIT or type(result.get("has_more")) is not bool:
        raise ValueError("공개 목록 형식 오류")
    out=[];seen=set()
    for row in rows:
        if not isinstance(row,dict):raise ValueError("공개 목록 형식 오류")
        rid=ws.route_id(row.get("id"))
        if rid in seen:raise ValueError("중복 경로 ID")
        seen.add(rid)
        aid=row.get("area_id")
        if type(aid) is not int or aid not in rc.EXTENTS:raise ValueError("지원하지 않는 지역")
        n=row.get("stop_count");downloads=row.get("downloads")
        if type(n) is not int or not 2<=n<=200 or type(downloads) is not int or not 0<=downloads<=10**12:
            raise ValueError("공개 경로 수치 오류")
        tags=row.get("tags")
        if not isinstance(tags,list) or len(tags)>16:raise ValueError("공개 분류 오류")
        out.append({"id":rid,"area_id":aid,"stop_count":n,"downloads":downloads,
                    "title":_text(row.get("title"),256),"author":_text(row.get("author"),256),
                    "summary":_text(row.get("summary"),2048),"area_name":_text(row.get("area_name"),128),
                    "tags":[_text(t,128) for t in tags]})
        for field in ("created_at","updated_at"):
            stamp=_optional_stamp(row.get(field))
            if stamp:out[-1][field]=stamp
    total=result.get("total")
    if type(total) is not int or total<len(out) or total>10**9:raise ValueError("공개 목록 수 오류")
    return {"items":out,"has_more":result["has_more"],"total":total}

def load(path=None):
    path=Path(path) if path is not None else cache_path()
    try:
        with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError("cache too large")
        data=json.loads(raw,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
        if data.get("version")!=1 or data.get("source")!=SOURCE:raise ValueError("cache schema")
        stamp=_text(data["updated_at"],64)
        if datetime.fromisoformat(stamp).tzinfo is None:raise ValueError("cache timestamp")
        return {"version":1,"source":SOURCE,"updated_at":stamp,**normalize(data)}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,ws.WorkshopError):
        return None

def _write(path,data):
    raw=rc._encode(data)
    if len(raw)>MAX_BYTES:raise ValueError("공개 목록 크기 제한 초과")
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with NamedTemporaryFile("wb",dir=path.parent,prefix=".workshop-cache-",delete=False) as f:
            tmp=Path(f.name);f.write(raw);f.flush()
        os.replace(tmp,path);tmp=None
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)

def permitted():
    return ws.local_access() is not None and ws.access_mode() in (ws.PUBLIC,ws.SHARE)

def refresh(db,path=None):
    """Exactly one list GET, no credentials/search terms, no retries. Prior cache survives failure."""
    if not permitted():raise ValueError("공개 열람이 꺼져 있습니다.")
    result=normalize(ws.list_routes(db,"all","all","","latest",1,LIMIT))
    if not permitted():raise ValueError("공개 열람 설정이 변경되었습니다.")
    data={"version":1,"source":SOURCE,"updated_at":datetime.now(timezone.utc).isoformat(),**result}
    _write(Path(path) if path is not None else cache_path(),data)
    return data

def fetch_many(db, identifiers, *, cancelled, progress):
    """Read a bounded explicit batch sequentially, without download counters or retries."""
    ids=tuple(dict.fromkeys(ws.route_id(rid) for rid in identifiers))
    if not ids or len(ids)>LIMIT or not permitted():
        raise ValueError("공개 목록 범위 오류")
    routes=[];failed=0;done=0
    for rid in ids:
        if cancelled() or not permitted():break
        try:route=fetch_selected(db,rid)
        except Exception:
            failed+=1
        else:routes.append(route)
        done+=1
        progress(done,len(ids))
    if not permitted():raise ValueError("공개 열람 설정이 변경되었습니다.")
    return {"routes":routes,"failed":failed,"total":len(ids),"done":done}

def fetch_selected(db,identifier):
    """Explicit single detail GET, never count downloads or upload identity."""
    if not permitted():raise ValueError("공개 열람이 꺼져 있습니다.")
    identifier=ws.route_id(identifier)
    raw=ws.fetch_route(db,identifier,download=False)["route"]
    if not permitted():raise ValueError("공개 열람 설정이 변경되었습니다.")
    # The existing workshop client validates bounds, region, content and stop count.
    points=[[p["x"],p["y"]] for p in raw["stops"]]
    stable={"id":identifier,"region":raw["area_id"],"title":raw["title"],
            "author":raw["author"],"summary":raw["summary"],"tags":raw["tags"],"points":points}
    revision=hashlib.sha256(rc._encode(stable)).hexdigest()
    route={"schema":rc.SCHEMA,"source":SOURCE,"route_id":identifier,"version":revision,
           "name":stable["title"],"region":stable["region"],"coord_frame":rc.NATIVE,
           "strokes":[{"id":"1","closed":None,"points":points}],
           "provenance":{"url":ws.OFFICIAL_ORIGIN+"/v1/workshop/routes/"+identifier,
             "revision":revision,"retrieved_at":datetime.now(timezone.utc).isoformat(),
             "author":stable["author"],"description":stable["summary"],"tags":stable["tags"],
             "rights":"Private local reference; no redistribution permission asserted.",
             "geometry_status":"verified_exact","source_warnings":[],"source_kind":"public workshop native coordinates"}}
    for field in ("created_at","updated_at"):
        stamp=_optional_stamp(raw.get(field))
        if stamp:route["provenance"][field]=stamp
    rc.validate(route)
    return route
