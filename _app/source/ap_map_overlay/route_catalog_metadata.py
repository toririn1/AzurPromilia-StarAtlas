"""Display-only route metadata from verified public snapshots, never mutate route files."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
from .app_meta import state_dir
from . import workshop_cache

def date_value(value):
    if not isinstance(value,str) or not 10<=len(value)<=64:return ""
    try:
        d=datetime.fromisoformat(value.replace("Z","+00:00"))
        if d.tzinfo is None:return ""
        return d.astimezone(timezone.utc).isoformat()
    except (ValueError,OverflowError):return ""

def metric(value):
    return value if type(value) is int and 0<=value<=10**12 else None

def read_guide_metadata():
    try:
        path=state_dir()/"guide_route_metadata.json"
        with path.open("rb") as f:raw=f.read(1024*1024+1)
        if len(raw)>1024*1024:return {}
        doc=json.loads(raw)
        if doc.get("version")!=1 or not isinstance(doc.get("items"),dict):return {}
        return doc["items"]
    except (OSError,ValueError,TypeError,AttributeError):return {}

def metadata(entry,guide,online):
    p=entry.get("provenance",{})
    src=entry["source"];rid=entry["route_id"]
    out={"created":date_value(p.get("created_at")),"updated":"","likes":None,"views":None,"downloads":None,"observed":"","reference_date":""}
    if src=="promilia-guide":
        g=guide.get(rid)
        if isinstance(g,dict) and g.get("title")==entry["name"] and g.get("summary")==p.get("description",""):
            out.update(created=date_value(g.get("created_at")),updated=date_value(g.get("updated_at")),
                       likes=metric(g.get("likes")),views=metric(g.get("views")),observed=date_value(g.get("observed")))
    elif src=="staratlas-workshop":
        r=online.get(rid)
        if isinstance(r,dict) and r.get("title")==entry["name"] and r.get("summary")==p.get("description",""):
            out.update(downloads=metric(r.get("downloads")),observed=date_value(r.get("_observed")),
                       created=date_value(r.get("created_at")) or out["created"])
    elif src=="vibe-curated-local":
        refs=p.get("source_refs",{})
        if isinstance(refs,dict):
            ds=[v.get("at") for v in refs.values() if isinstance(v,dict)]
            ds=[d for d in ds if isinstance(d,str) and len(d)==10 and d[4:5]=="-" and d[7:8]=="-"]
            if ds:out["reference_date"]=max(ds)
    return out

def online_metadata(data=None):
    if data is None:data=workshop_cache.load()
    if not isinstance(data,dict):return {}
    return {str(r["id"]):{**r,"_observed":data.get("updated_at")} for r in data.get("items",[])}

def local_day(value):
    stamp=date_value(value)
    return datetime.fromisoformat(stamp).astimezone(timezone(timedelta(hours=9))).date().isoformat() if stamp else ""

def compact(m):
    date="등록 "+local_day(m["created"]) if m["created"] else ("원본 공략 "+m["reference_date"] if m["reference_date"] else "등록일 미제공")
    counts=[f'{label} {m[k]:,}' for k,label in (("likes","추천"),("views","조회"),("downloads","다운로드")) if m[k] is not None]
    return date+" · "+(" / ".join(counts) if counts else "이용 수치 미제공")

def detail(m):
    s=compact(m)
    if m["updated"]:s+="\n수정일: "+local_day(m["updated"])
    if m["observed"]:s+="\n이용 수치 확인일: "+local_day(m["observed"])
    if m["reference_date"]:s+="\n원본 공략 날짜이며 경로 등록일은 확인되지 않았습니다."
    return s

def order_rows(rows,mode):
    if mode in ("likes","views","downloads"):
        return sorted(rows,key=lambda r:(r["meta"][mode] is None,-(r["meta"][mode] or 0),r["title"].casefold()))
    if mode=="latest":
        return sorted(rows,key=lambda r:r["meta"]["created"],reverse=True)
    # One route from each source per round: avoid hiding domestic sources under
    # a large alphabetical block. No claim that first result is the best route.
    priority=("promilia-guide","vibe-curated-local","staratlas-workshop","apbettermap-builtin")
    groups={}
    for r in rows:groups.setdefault(r["entry"]["source"],[]).append(r)
    for g in groups.values():
        g.sort(key=lambda r:r["meta"]["created"],reverse=True)
    keys=sorted(groups,key=lambda k:(priority.index(k) if k in priority else len(priority),k))
    return [groups[k][i] for i in range(max((len(g) for g in groups.values()),default=0))
            for k in keys if i<len(groups[k])]
